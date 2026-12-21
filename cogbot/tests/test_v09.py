"""Exercise real task storage, overlays, tool permissions, verification and rollback."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cogbot import autonomy, contracts, coordinated, engine, jobs, native, runner
from cogbot.credentials import Keys
from cogbot.shell import Session
from cogbot.tools import Tools

GOAL = "Edit price.py and sale.py to double the price. Add a handling fee."
PLAN = json.dumps([dict(ids=[i], files=[name], action="Update " + name, check="Check the result")
                   for i, name in enumerate(("price.py", "sale.py"), 1)])
REVIEW = json.dumps([dict(id=i, met=True, reason="Changed calculation", path=p, evidence=e)
                     for i, (p, e) in enumerate([("price.py", "return x * 2"),
                                                  ("sale.py", "return price.total(x) + 1")], 1)])


class TaskTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(directory) / "sample"
        self.root.mkdir()
        self.enterContext(patch("cogbot.sessions.profile", return_value=Path(directory)/"projects"/"work"))
        (self.root/"price.py").write_bytes(b"def total(x):\n    return x\n")
        (self.root/"sale.py").write_bytes(b"import price\ndef invoice(x):\n    return price.total(x)\n")
        self.opts = SimpleNamespace(repo=self.root, provider="local", port=1234, runtime="portable", steps=4,
                                    model="fake", keys=Keys(), mode="code", include_untracked=False,
                                    test=None, no_save=False)
        self.chat = Session(self.opts)
        self.chat.refresh()
        self.work = self.chat.work
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch.object(engine, "portable", side_effect=self.model))
        self.prompts = []

    def model(self, tools, opts, prompt):
        self.prompts.append(prompt)
        self.assertTrue(tools.files_only and opts.repairing)
        self.assertFalse({"cog_lsp", "cog_test", "cog_terminal"} & tools.schemas.keys())
        if opts.mode == "plan":
            self.assertNotIn("cog_edit", tools.schemas)
            return PLAN if prompt.startswith(autonomy.PLAN) else REVIEW
        if "Fix the following" in prompt:
            path, old, new = "price.py", "return x * 2", "return 2 * x"
        elif "price.py" not in tools.work.edits:
            path, old, new = "price.py", "return x", "return x * 2"
        else:
            path, old, new = "sale.py", "return price.total(x)", "return price.total(x) + 1"
        result = tools.call("cog_edit", dict(path=path, old=old, new=new))
        self.assertIn("result", result)
        return "proposed"

    def record(self):
        target, = jobs.directory(self.work).glob("*.json")
        return target, jobs.load(target)

    def test_durable_steps_and_collect(self):
        self.chat.handle("/auto " + GOAL)
        target, state = self.record()
        self.assertEqual(state["status"], "untested")
        self.assertEqual(state["cursor"], 2)
        self.assertEqual(len(self.chat.work.edits), 2)
        self.assertTrue(self.chat.saved)
        self.assertIn("return x * 2", self.prompts[2])
        self.assertIn("return price.total(x) + 1", self.prompts[3])
        self.assertNotIn("x * 2", (self.root/"price.py").read_text())
        self.chat.handle("/discard")
        self.chat.handle("/tasks")
        self.chat.handle("/task " + target.stem)
        self.chat.handle("/collect " + target.stem)
        self.assertEqual(self.chat.work.edits, state["edits"])
        self.assertIn("Tests not run", self.out.getvalue())
        with patch("builtins.input", return_value="delete"):
            self.chat.handle("/delete-task " + target.stem)
        self.assertFalse(target.exists())

    def test_control_state_and_secrets(self):
        self.opts.no_save = True
        with self.assertRaisesRegex(ValueError, "no-save"):
            self.chat.handle("/auto " + GOAL)
        self.opts.no_save = False
        self.opts.keys.set("local", "unpublished-secret")
        with self.assertRaisesRegex(ValueError, "credential"):
            self.chat.handle("/background use unpublished-secret")
        self.assertFalse(jobs.directory(self.work).exists())
        for bad in ("../config", "abc", ""):
            with self.assertRaises(ValueError):
                self.chat.handle("/task " + bad)

    def test_refuse_host_and_declined_test(self):
        self.opts.test = ["python", "test.py"]
        self.work.sandbox = "host"
        with self.assertRaisesRegex(ValueError, "Host"):
            self.chat.handle("/auto " + GOAL)
        self.work.sandbox = "docker"
        with patch.object(runner, "authorize", side_effect=ValueError("declined")), self.assertRaises(ValueError):
            self.chat.handle("/auto " + GOAL)
        self.assertFalse(self.prompts)

    def test_repair_rechecks_actual_combined_diff(self):
        self.opts.test = ["python", "check.py"]
        def model(tools, opts, prompt):
            return self.model(tools, opts, prompt).replace("x * 2", "2 * x") if "return 2 * x" in prompt else self.model(tools, opts, prompt)
        with patch.object(engine, "portable", side_effect=model), patch.object(runner, "authorize") as approve, \
                patch.object(runner, "execute", side_effect=[(0, "baseline"), (0, "step"), (1, 'File "price.py", line 2\nfailed'), (0,"ok")]) as tests:
            self.chat.handle("/auto " + GOAL)
        self.assertEqual(approve.call_count, 1)
        self.assertEqual(tests.call_count, 4)
        self.assertIn("price.py lines 1", self.prompts[-2])
        self.assertTrue(all(call.kwargs["approved"] for call in tests.call_args_list))
        target, state = self.record()
        self.assertEqual(state["status"], "ready")
        self.assertNotIn("failed", target.read_text())

    def test_missing_evidence_retries_read_only_on_green(self):
        self.opts.test = ["python", "check.py"]
        def model(tools, opts, prompt):
            if prompt.startswith(autonomy.REVIEW) and "The previous review" not in prompt:
                return "bad json"
            return self.model(tools, opts, prompt)
        with patch.object(engine, "portable", side_effect=model) as agent, patch.object(runner, "authorize"), \
                patch.object(runner, "execute", return_value=(0, "ok")) as tests:
            self.chat.handle("/auto " + GOAL)
        self.assertEqual(tests.call_count, 3)
        self.assertEqual(agent.call_count, 5)
        self.assertEqual(agent.call_args.args[1].mode, "plan")
        self.assertEqual(self.record()[1]["status"], "ready")

    def test_failure_preserves_best_passing_version(self):
        self.opts.test = ["python", "check.py"]
        def model(tools, opts, prompt):
            if prompt.startswith(autonomy.REVIEW):
                return json.dumps([dict(id=1, met=False, reason="Missing requested behavior")])
            if "return 2 * x" in prompt:
                return "No edits"
            return self.model(tools, opts, prompt)
        with patch.object(engine, "portable", side_effect=model), patch.object(runner, "authorize"), \
                patch.object(runner, "execute", side_effect=[(0,"baseline"), (0,"step"), (0,"ok"), (1,"failed")]) as tests:
            self.chat.handle("/auto " + GOAL)
        self.assertEqual(tests.call_count, 4)
        _, state = self.record()
        self.assertEqual((state["status"], state["test"]), ("needs-review", 0))
        self.assertIn("x * 2", self.chat.work.edits["price.py"])

    def test_typed_steps_and_compound_requirement_coverage(self):
        self.assertEqual(autonomy.requirements("Fix total and add logging. Preserve error behavior."),
                         ["Fix total", "add logging.", "Preserve error behavior."])
        for review, required in ((False, "ids"), (True, "evidence")):
            schema = autonomy.checklist(review)
            self.assertIn(required, schema["items"]["required"])
            self.assertFalse(schema["items"]["additionalProperties"])

    def test_no_fabricated_evidence_or_missing_ids(self):
        self.work.edit("price.py", "return x", "return x * 2")
        rows = autonomy.requirements(GOAL)
        for data in ("[]", "nonsense", '[{"id":1,"met":true,"path":"price.py","evidence":"def total(x):"}]',
                     json.dumps(json.loads(REVIEW)*2)):
            self.assertFalse(any(r["met"] for r in autonomy.assess(data, rows, self.work)))
        self.assertEqual([r["met"] for r in autonomy.assess(REVIEW, rows, self.work)], [True, False])
        for data in ("x", json.dumps(json.loads(PLAN)[:1]), '[{"ids":[99]}]'):
            steps = autonomy.plan(data, rows, self.work)
            self.assertEqual({i for step in steps for i in step["ids"]}, {1, 2})
        self.assertIn("sale.py", str(autonomy.checks(self.work, GOAL)))

    def test_cancel_and_continue_checkpoint(self):
        def model(tools, opts, prompt):
            result = self.model(tools, opts, prompt)
            if opts.mode == "code":
                self.chat.handle("/cancel " + self.record()[0].stem)
            return result
        with patch.object(engine, "portable", side_effect=model):
            self.chat.handle("/auto " + GOAL)
        target, state = self.record()
        self.assertEqual((state["cursor"], state["status"]), (1, "cancelled"))
        self.assertFalse(self.chat.work.edits)
        self.chat.handle("/continue " + target.stem)
        self.assertEqual(jobs.load(target)["status"], "untested")
        self.assertEqual(len(self.prompts), 4)

    def test_error_preserves_last_complete_step(self):
        def model(tools, opts, prompt):
            result = self.model(tools, opts, prompt)
            if len(tools.work.edits) == 2:
                raise RuntimeError("do not store this")
            return result
        with patch.object(engine, "portable", side_effect=model), self.assertRaises(RuntimeError):
            self.chat.handle("/auto " + GOAL)
        target, state = self.record()
        self.assertEqual(state["cursor"], 1)
        self.assertEqual(list(state["edits"]), ["price.py"])
        self.assertNotIn("do not store this", target.read_text())
        self.chat.handle("/continue " + target.stem)
        self.assertEqual(len(self.chat.work.edits), 2)

    def test_stale_work_locked_task_or_changed_settings(self):
        self.chat.handle("/auto " + GOAL)
        self.chat.handle("/discard")
        target, _ = self.record()
        with jobs.exclusive(target), self.assertRaisesRegex(ValueError, "running"):
            self.chat.handle("/continue " + target.stem)
        self.opts.test = ["changed"]
        with self.assertRaisesRegex(ValueError, "test command"):
            self.chat.handle("/collect " + target.stem)
        self.opts.test = None
        (self.root/"unrelated").write_text("changed")
        with self.assertRaisesRegex(ValueError, "revision"):
            self.chat.handle("/collect " + target.stem)
        self.assertFalse(self.chat.work.edits)

    def test_body_edits_preserve_signatures_and_delegation(self):
        tools = Tools(self.work, "code")
        pair = coordinated.pair(self.work, "Fix invoice", list(self.work.base))
        self.assertTrue(pair)
        for body in ("return 10", "return price.total(x)\n\ndef unrelated(): pass", "return ("):
            with self.assertRaises(ValueError):
                coordinated.accept(tools, json.dumps(dict(implementation="return x*2", caller=body)), pair, ())
            self.assertFalse(self.work.edits)
        proposal = json.dumps(dict(implementation="return x*2", caller="return price.total(x) + 1"))
        with patch.object(native, "run_agent", return_value=proposal):
            native.structured(object, tools, self.opts, "", set(), tuple(self.work.base), task="Fix invoice")
        self.assertEqual(len(self.work.edits), 2)
        self.assertTrue(self.work.edits["sale.py"].startswith("import price\ndef invoice(x):"))

    def test_echoed_signature_is_checked_before_removal(self):
        pair = coordinated.pair(self.work, "Fix invoice", list(self.work.base))
        fn = pair[0]
        self.assertEqual(fn.replacement(fn.source), fn.source)
        self.assertEqual(fn.replacement("def total(x): return x + 1"), "def total(x):\n    return x + 1")
        with self.assertRaises(ValueError):
            fn.replacement("def total(x, y): return y")

    def test_static_import_and_arity_checks(self):
        self.work.edit("price.py", "total(x)", "total(x, y)")
        self.assertIn("incompatible", str(contracts.broken(self.work)))
        self.work.edit("sale.py", "total(x)", "total(x, y=2)")
        self.assertFalse(contracts.broken(self.work))
        self.work.base["another.py"] = "from price import total as charge\ncharge(1)"
        self.work.edit("price.py", "def total", "def amount")
        self.assertIn("imports missing price.total", str(contracts.broken(self.work)))

    def test_namespace_rename_and_compatibility_alias(self):
        self.work.edit("price.py", "def total", "def amount")
        self.assertIn("sale.py calls missing price.total", contracts.broken(self.work))
        self.work.edit("price.py", "return x", "return x\n\ntotal = amount")
        self.assertFalse(contracts.broken(self.work))

    def test_preexisting_problems_do_not_block_unrelated_edits(self):
        self.work.base["sale.py"] = "import price as p\np.total(1, 2)\n"
        self.work.edit("price.py", "return x", "return x * 2")
        self.assertFalse(contracts.broken(self.work))
        self.work.edit("price.py", "def total", "def amount")
        self.assertIn("calls missing p.total", str(contracts.broken(self.work)))

    def test_apply_failure_rolls_back_and_keeps_diff(self):
        self.work.edit("new/helper.py", "", "note")
        self.work.edit("price.py", "return x", "return x*2")
        self.work.edit("sale.py", "invoice", "show")
        replace = os.replace
        def fail(src, dst):
            if dst.name == "sale.py":
                raise OSError("simulated")
            return replace(src, dst)
        with patch("os.replace", side_effect=fail), self.assertRaisesRegex(ValueError, "No changes retained"):
            self.chat.changes.apply(self.work)
        self.assertEqual((self.root/"price.py").read_text(), self.work.base["price.py"])
        self.assertFalse((self.root/"new").exists())
        self.assertFalse(self.chat.changes.items(self.work))
        self.assertEqual(len(self.work.edits), 3)

    def test_rollback_preserves_external_write(self):
        self.work.edit("price.py", "return x", "return x*2")
        self.work.edit("sale.py", "invoice", "show")
        replace = os.replace
        def fail(src, dst):
            if dst.name == "sale.py":
                (self.root/"price.py").write_text("# concurrent change")
                raise OSError("simulated")
            return replace(src, dst)
        with patch("os.replace", side_effect=fail), self.assertRaisesRegex(RuntimeError, "price.py"):
            self.work.apply()
        self.assertEqual((self.root/"price.py").read_text(), "# concurrent change")


if __name__ == "__main__":
    unittest.main()
