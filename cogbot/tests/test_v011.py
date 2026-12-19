"""Cross-file transactions, grounded reviews and recovery from repair regressions."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cogbot import autonomy, coordinated, engine, jobs, native, proposals, runner
from cogbot.credentials import Keys
from cogbot.tools import Tools
from cogbot.workspace import Workspace

GOAL = "Fix display. The helper joins words. The public wrapper uppercases the result."
FIRST = "return '-'.join(words)"
SECOND = "return formatter.joined(words).upper()"


class MultiFile(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        (self.root / "formatter.py").write_text("def joined(words):\n    return words[0]\n")
        (self.root / "view.py").write_text(
            "import formatter\ndef display(words):\n    return formatter.joined(words)\n")
        self.work = Workspace(self.root)
        self.paths = list(self.work.base)
        self.tools = Tools(self.work, "code")
        self.opts = SimpleNamespace(runtime="hermes", provider="ollama", model="fixture", port=11434,
                                    test=None, keys=Keys(), steps=7, mode="code", history=[], include_untracked=False)

    def transaction(self, *changes):
        responses = [json.dumps(dict(implementation=lower, caller=upper)) for lower, upper in changes]
        with patch.object(native, "run_agent", side_effect=responses) as agent:
            reply = native.structured(object, self.tools, self.opts, "", set(), self.paths, task=GOAL)
        self.assertLessEqual(agent.call_count, 2)
        return reply, agent

    def test_repair_missing_layer_without_losing_first_body(self):
        for first in ((FIRST, ""), ("", SECOND)):
            self.work.edits.clear()
            reply, agent = self.transaction(first, ("" if first[0] else FIRST, "" if first[1] else SECOND))
            self.assertEqual(set(self.paths), self.work.edits.keys())
            self.assertIn("Missing", agent.call_args.args[3])
            self.assertIn("2 replacements", reply)
            self.assertIn("words[0]", (self.root / "formatter.py").read_text())

    def test_simple_wrapper_preserves_delegation_by_construction(self):
        self.transaction((FIRST, ""), ("", "result.upper()"))
        code = self.work.edits["view.py"]
        self.assertIn("result = formatter.joined(words)", code)
        self.assertIn("return result.upper()", code)
        self.assertEqual(code.count("formatter.joined("), 1)

    def test_transform_must_use_result_as_data(self):
        for body in ("'result'", "result", "words[0]", "result\nraise Exception()"):
            self.transaction((FIRST, body), (FIRST, body))
            self.assertFalse(self.work.edits)

    def test_nontrivial_wrapper_keeps_general_protocol(self):
        for value in ("formatter.joined(words).upper()", "formatter.joined(words[1:])",
                      "formatter.joined(words) if words else ''"):
            self.work.edits.clear()
            self.work.edit("view.py", "formatter.joined(words)", value)
            linked = coordinated.pair(self.work, GOAL, self.paths)
            self.assertTrue(linked)
            self.assertIsNone(coordinated.forwarder(linked))

    def test_failed_repair_stages_neither_change(self):
        for body in ("", "return formatter.joined( words ) # now uppercase", "return 'fixed'"):
            reply, _ = self.transaction((FIRST, body), (FIRST, body))
            self.assertFalse(self.work.edits)
            self.assertIn("No edits", reply)

    def test_existing_proposal_survives_recursion_and_broken_arguments(self):
        self.work.edit("formatter.py", "words[0]", "words[-1]")
        before = self.work.edits.copy()
        for body in ("return formatter.joined()",
                     "return formatter.joined(words) + display(words)"):
            self.transaction((FIRST, body), (FIRST, body))
            self.assertEqual(before, self.work.edits)

    def test_refusal_on_retry_never_replays_first_proposal(self):
        self.transaction((FIRST, ""), ("", ""))
        self.assertFalse(self.work.edits)

    def test_do_not_force_edit_for_context_or_preservation(self):
        for request in ("Fix the helper. Keep the public wrapper unchanged.",
                        "Change display. Caller and implementation must stay compatible.",
                        "Fix the core result. API passes through the same result."):
            self.assertFalse(coordinated.changes_both(request))
        self.assertTrue(coordinated.changes_both(GOAL))

    def test_explicit_multi_file_scope(self):
        request = "Update a.py, b.py, and c.py using example.py as a guide. Read docs.md."
        self.assertEqual(proposals.explicit_targets(request), ("a.py", "b.py", "c.py"))
        self.work.edit("formatter.py", "words[0]", "words[-1]")
        self.assertIn("a.py, b.py, c.py", str(autonomy.checks(self.work, request)))
        self.assertFalse(proposals.explicit_targets("Do not edit a.py. See b.py for context."))

    def test_named_transaction_rejects_incomplete_edits(self):
        self.work.base["page.py"] = "from view import display\nprint(display([]))"
        goal = "Update formatter.py, view.py and page.py to display the updated message."
        selected = proposals.transaction_paths(self.work, goal)
        self.assertEqual(selected, ("formatter.py", "view.py", "page.py"))
        edits = [dict(path="formatter.py", old="return words[0]", new=FIRST),
                 dict(path="view.py", old="return formatter.joined(words)", new=SECOND),
                 dict(path="page.py", old="display([])", new="display(['ok'])")]
        with self.assertRaisesRegex(ValueError, "page.py"):
            proposals.accept(self.tools, json.dumps(dict(edits=edits[:2])), selected, selected)
        self.assertFalse(self.work.edits)
        proposals.accept(self.tools, json.dumps(dict(edits=edits)), selected, selected)
        self.assertEqual(set(self.work.edits), set(selected))
        self.assertFalse(autonomy.checks(self.work, goal))

    def test_fixed_slots_preserve_guardrails_and_retry_incomplete_response(self):
        slots = {"formatter.py": dict(old="return words[0]", new=FIRST),
                 "view.py": dict(old="return formatter.joined(words)", new=SECOND)}
        attempts = [native.IncompleteResponse("repetition"), json.dumps(slots)]
        with patch.object(native, "run_agent", side_effect=attempts) as model:
            native.structured(object, self.tools, self.opts, GOAL, set(), self.paths, self.paths, slots=True)
        self.assertEqual(model.call_count, 2)
        self.assertIn("did not finish", model.call_args.args[3])
        self.assertEqual(set(self.work.edits), set(self.paths))
        self.assertEqual(set(proposals.slots(self.paths)["properties"]), set(self.paths))

    def test_invalid_slots_never_leave_half_a_proposal(self):
        base = {"formatter.py": dict(old="return words[0]", new=FIRST)}
        for invalid in (json.dumps(base), json.dumps(dict(base, **{"view.py": dict(old="missing", new="x")})),
                        json.dumps(dict(base, **{"view.py": dict(old="", new="")})),
                        '{"view.py":{},"view.py":{}}', '{"formatter.py":false,"view.py":{}}'):
            with self.assertRaises(ValueError):
                proposals.accept_slots(self.tools, invalid, self.paths, self.paths)
            self.assertFalse(self.work.edits)
        self.opts.steps = 1
        with patch.object(native, "run_agent", side_effect=native.IncompleteResponse()) as model:
            with self.assertRaises(native.IncompleteResponse):
                native.structured(object, self.tools, self.opts, GOAL, set(), self.paths, slots=True)
            self.assertEqual(model.call_count, 1)

    def test_transaction_scope_falls_back_for_uncertain_or_large_edits(self):
        self.work.base["test_cost.py"] = "assert 1"
        self.work.base["long.py"] = "x" * 6100
        for request in ("Update formatter.py and unknown.py", "Update formatter.py and test_cost.py",
                        "Update formatter.py and long.py", "Update formatter.py and view.py, see data.txt",
                        "Update formatter.py and view.py and create page.py"):
            self.assertFalse(proposals.transaction_paths(self.work, request))

    def test_three_file_plan_producer_first(self):
        self.work.base["page.py"] = "from view import display\nprint(display([]))"
        steps = [dict(ids=[i], action=path, files=[path], check="inspect")
                 for i, path in enumerate(("page.py", "view.py", "formatter.py"), 1)]
        ordered = autonomy.plan(json.dumps(steps), ["page", "view", "format"], self.work)
        self.assertEqual(ordered, steps[::-1])
        self.work.base["formatter.py"] = "import page\n" + self.work.base["formatter.py"]
        self.assertEqual(autonomy.dependency_order(steps, self.work), steps)

    def test_review_cannot_substitute_wrong_file_or_comment(self):
        self.transaction((FIRST, SECOND))
        self.work.edit("view.py", "import formatter", "# done\nimport formatter")
        changes = autonomy.changed_lines(self.work)
        self.assertNotIn("# done", changes["view.py"].values())
        self.assertEqual(autonomy.references(changes), {"C1": ("formatter.py", "L2"), "C2": ("view.py", "L4")})
        for token, expected in (("C1", False), ("NONE", False), ("C99", False), ("C2", True)):
            reply = json.dumps([dict(id=1, reference=token, met=True, reason="Implemented")])
            result, = autonomy.assess(reply, ["Edit view.py to format the output."], self.work)
            self.assertIs(result["met"], expected)

    def test_local_review_schema_only_accepts_visible_ids(self):
        self.transaction((FIRST, SECOND))
        with patch.object(engine, "hermes", return_value="[]") as model:
            autonomy.infer(self.work, self.opts, "plan", autonomy.REVIEW + GOAL, GOAL)
        tools, opts, prompt = model.call_args.args
        self.assertNotIn("cog_edit", tools.schemas)
        item = opts.checklist["items"]
        self.assertEqual(set(item["properties"]), set(item["required"]))
        self.assertEqual(item["properties"]["reference"]["enum"], ["C1", "C2", "NONE"])
        self.assertIn("reference", prompt)

    def test_repair_resumes_from_passing_diff_and_never_stores_logs(self):
        self.opts.test = ["python", "verify.py"]
        state = dict(goal=GOAL, requirements=autonomy.requirements(GOAL), status="queued", cursor=0,
                     plan=[dict(files=self.paths, ids=[1, 2], action="Fix both", check="verify")],
                     test=None, review=[], issues=[], edits={}, id="0123456789ab",
                     settings=jobs.settings(self.work, self.opts), snapshot=jobs.snapshot(self.work),
                     version=1, project=self.root.name)
        target = self.root / "0123456789ab.json"
        jobs.save(target, state, self.opts)
        turns = []
        def model(work, opts, mode, prompt, goal):
            if mode == "plan":
                if len(turns) > 1 and interrupted:
                    raise RuntimeError("model stopped")
                return '[{"id":1,"met":false,"reason":"Check one more edge case."}]'
            turns.append(prompt)
            if len(turns) == 1:
                work.edit("formatter.py", "words[0]", "'-'.join(words)")
                work.edit("view.py", "joined(words)", "joined(words).upper()")
            elif len(turns) == 2:
                work.edit("view.py", ".upper()", ".lower()")
            return "proposal"

        for interrupted in (False, True):
            turns.clear()
            self.work.edits.clear()
            initial = dict(state)
            with patch.object(autonomy, "infer", side_effect=model), patch.object(
                    runner, "execute", side_effect=[(0, "ok"), (1, "raw diagnostic")]) as checks:
                if interrupted:
                    with self.assertRaises(RuntimeError):
                        jobs.run(self.work, self.opts, target, initial)
                else:
                    jobs.run(self.work, self.opts, target, initial)
                    self.assertIn("last passing proposal", turns[2])
                    self.assertEqual(checks.call_count, 2)
            saved = jobs.load(target)
            self.assertNotIn("raw diagnostic", target.read_text())
            self.assertEqual(saved["test"], 0)
            self.assertIn(".upper()", saved["edits"]["view.py"])
            self.assertEqual(saved["status"], "paused" if interrupted else "needs-review")
            if not interrupted:
                self.assertEqual([r["test"] for r in saved["rounds"]], [0, 1])
                self.assertIn("test exit 1", jobs.describe(saved))


if __name__ == "__main__":
    unittest.main()
