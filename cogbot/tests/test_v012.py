"""Behavioral regressions for semantic review and repair across file boundaries."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cogbot import autonomy, coordinated, diagnostics, engine, native, proposals, runner, semantics
from cogbot.credentials import Keys
from cogbot.shell import Session
from cogbot.tools import Tools

TASK = "Update invoice. The helper doubles units. The public wrapper adds one."
FIRST = "return 2 * n"
SECOND = "return pricing.charge(n) + 1"
PROPOSAL = json.dumps(dict(implementation=FIRST, caller=SECOND))


class Pair(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        (self.root / "pricing.py").write_bytes(b"def charge(n):\n    return n\n")
        (self.root / "store.py").write_bytes(b"import pricing\ndef invoice(n):\n    return pricing.charge(n)\n")
        self.opts = SimpleNamespace(repo=self.root, runtime="portable", provider="local", model="demo", mode="code",
                                    keys=Keys(), test=["python", "verify.py"], port=1234, steps=3, remaining_steps=2,
                                    history=[], no_save=True, include_untracked=False)
        self.session = Session(self.opts)
        self.session.refresh()
        self.work = self.session.work
        self.tools = Tools(self.work, "code")
        self.paths = tuple(self.work.base)
        self.pair = coordinated.pair(self.work, TASK, self.paths)

    def attempt(self, body):
        return coordinated.accept(self.tools, json.dumps(dict(implementation=FIRST, caller=body)),
                                  self.pair, (), distinct=True)

    def test_discarded_result_and_overwritten_alias(self):
        for body in ("pricing.charge(n)\nreturn n + 1",
                     "charge = pricing.charge(n)\ncharge = n\nreturn charge + 1",
                     "result = pricing.charge(n)\nreturn 'result'"):
            with self.assertRaisesRegex(ValueError, "discards"):
                self.attempt(body)
            self.assertEqual(self.work.edits, {})

    def test_result_through_multiple_bindings(self):
        self.attempt("a = pricing.charge(n)\nb = a + 1\nreturn b")
        self.assertEqual(set(self.work.edits), set(self.paths))
        self.assertEqual((self.root / "pricing.py").read_text(), self.work.base["pricing.py"])

    def test_control_flow_is_inconclusive(self):
        self.assertIsNone(semantics.python_flow(
            "def f(n):\n    if n: return pricing.charge(n)\n    return 0", "pricing.charge"))

    def review(self, proposed, review):
        with patch.object(native, "run_agent", side_effect=[proposed, review]) as model:
            reply = native.structured(object, self.tools, self.opts, "", set(), self.paths, task=TASK)
        return reply, model

    def test_reviewer_corrects_only_the_broken_layer(self):
        candidate = json.dumps(dict(implementation="return n * 3", caller=SECOND))
        review = json.dumps(dict(input="2", expected="4", observed="6", implementation=FIRST, caller=""))
        answer, model = self.review(candidate, review)
        self.assertEqual(model.call_count, 2)
        self.assertIn("n * 3", model.call_args.args[3])
        self.assertIn("counterexample", answer)
        self.assertIn(FIRST, self.work.edits["pricing.py"])
        self.assertIn(SECOND, self.work.edits["store.py"])

    def test_reviewer_cannot_drop_prior_changes(self):
        self.work.base["other.txt"] = "unchanged"
        self.work.edit("other.txt", "unchanged", "pending")
        for bad in (json.dumps(dict(input="2", expected="3", observed="3", implementation="return 9", caller="")),
                    json.dumps(dict(input="2", expected="4", observed="0", implementation="", caller="return 42")),
                    "unparseable", native.IncompleteResponse("truncated")):
            self.work.edits = {"other.txt": "pending"}
            self.review(PROPOSAL, bad)
            self.assertIn(SECOND, self.work.edits["store.py"])
            self.assertIn(FIRST, self.work.edits["pricing.py"])
            self.assertEqual(self.work.edits["other.txt"], "pending")

    def test_review_does_not_expand_scope(self):
        changed = json.dumps(dict(input="0", expected="1", observed="0", implementation="", caller=SECOND))
        with self.assertRaisesRegex(ValueError, "scope"):
            coordinated.correction(changed, json.dumps(dict(implementation=FIRST, caller="")), False)

    def test_one_turn_and_exhausted_budgets(self):
        for self.opts.steps, self.opts.remaining_steps in ((1, 1), (3, 0)):
            self.work.edits.clear()
            _, model = self.review(PROPOSAL, "unused")
            self.assertEqual(model.call_count, 1)

    def test_reject_incompatible_batch_then_accept_synchronized_fix(self):
        batch = {"pricing.py": dict(old="charge(n)", new="charge(n, rate)"),
                 "store.py": dict(old="pricing.charge(n)", new="pricing.charge(n) + 1")}
        with self.assertRaisesRegex(ValueError, "incompatible"):
            proposals.accept_slots(self.tools, json.dumps(batch), self.paths, self.paths)
        self.assertFalse(self.work.edits)
        batch["store.py"]["new"] = "pricing.charge(n, 2)"
        proposals.accept_slots(self.tools, json.dumps(batch), self.paths, self.paths)
        self.assertEqual(set(self.work.edits), set(self.paths))

    def test_cross_file_check_catches_false_green(self):
        def model(tools, opts, task):
            if "cross-file failures" in task:
                self.assertIn("incompatible", task)
                tools.work.edit("store.py", "charge(n)", "charge(n, 2)")
            else:
                tools.work.edit("pricing.py", "charge(n)", "charge(n, rate)")
            return "Proposed"

        with patch.object(runner, "authorize"), patch.object(engine, "portable", side_effect=model), \
                patch.object(runner, "execute", return_value=(0, "ok")) as check:
            self.assertTrue(runner.repair(self.session, "2", task="Add a rate"))
        self.assertEqual(check.call_count, 3)
        self.assertEqual(set(self.session.work.edits), set(self.paths))

    def test_fix_restores_earlier_overlay_before_retry(self):
        prompts = []
        failed = "FAILED test_bill.py::test_due - mismatch"
        extra = "\nFAILED test_bill.py::test_tax - mismatch"

        def model(tools, opts, task):
            prompts.append(task)
            if len(prompts) == 1:
                tools.work.edit("pricing.py", "return n", FIRST)
            elif len(prompts) == 2:
                tools.work.edit("pricing.py", FIRST, "return 99")
            else:
                self.assertIn("Restored", task)
                self.assertIn("test_tax", task)
                self.assertIn(FIRST, self.session.work.edits["pricing.py"])
                tools.work.edit("store.py", "return pricing.charge(n)", SECOND)
            return "Proposed"

        reports = [(1, failed + extra), (1, failed), (1, failed + extra), (0, "ok")]
        with patch.object(runner, "authorize") as approved, patch.object(engine, "portable", side_effect=model), \
                patch.object(runner, "execute", side_effect=reports) as checks:
            self.assertTrue(runner.repair(self.session, "3"))
        approved.assert_called_once()
        self.assertEqual(checks.call_count, 4)
        self.assertEqual(set(self.session.work.edits), set(self.paths))

    def test_auto_keeps_smallest_failure_set_and_does_not_save_diagnostics(self):
        state = dict(goal=TASK, requirements=[TASK], cursor=0, status="queued", checks=0,
                     plan=[dict(files=list(self.paths), ids=[1], action="Update", check="Verify")])
        failed = "FAILED test_a.py::test_round"
        extra = "\nFAILED test_a.py::test_more"
        prompts = []

        def model(work, opts, mode, prompt, goal):
            if mode == "plan":
                return '[{"id":1,"met":false,"reason":"Incomplete"}]'
            prompts.append(prompt)
            number = len(prompts)
            if number < 4:
                work.edits["pricing.py"] = f"def charge(n):\n    return n * {number + 1}\n"
            return "Proposal"

        with patch.object(autonomy, "infer", side_effect=model), patch.object(
                runner, "execute", side_effect=[(1, failed + extra), (1, failed), (1, failed + extra)]):
            autonomy.execute(self.work, self.opts, state, lambda: None, lambda: None)
        self.assertEqual(state["status"], "needs-review")
        self.assertIn("n * 3", state["edits"]["pricing.py"])
        self.assertIn("fewer failing tests", prompts[-1])
        self.assertNotIn("test_round", json.dumps(state))

    def test_diagnostic_identifiers_and_evidence(self):
        output = ("FAILED tests/test_net.py::test_fetch[0] - error\nFAIL: test_a (pkg.Test.test_a)\n"
                  "--- FAIL: TestCost (0.00s)\ntest calc::ratio ... FAILED\nAssertionError: 2 != 3\n")
        self.assertEqual(diagnostics.failed_tests(output), {
            "tests/test_net.py::test_fetch[0]", "test_a (pkg.Test.test_a)", "TestCost", "calc::ratio"})
        self.assertIn("2 != 3", runner.failure_context(self.work, output + "x" * 5000))
        self.assertFalse(diagnostics.failed_tests("2 failed, 1 passed"))

    def test_sensitive_report_never_reaches_model(self):
        self.opts.keys.session["fixture"] = "confidential-sample"
        with patch.object(runner, "authorize"), patch.object(engine, "portable") as model, \
                patch.object(runner, "execute", return_value=(1, "AssertionError: confidential-sample")):
            self.assertFalse(runner.repair(self.session, "2"))
        model.assert_not_called()
