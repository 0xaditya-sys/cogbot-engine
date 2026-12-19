"""Check observable proposals, approvals, retrieval and rollback with no live credentials."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cogbot import engine, focus, native, proposals, runner
from cogbot.credentials import Keys
from cogbot.shell import Session
from cogbot.tools import Tools


class Intelligence(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for path, content in {
            "lib/__init__.py": "from .maths import triple\n",
            "lib/maths.py": "def triple(x):\n    return x\n",
            "main.py": "from lib.maths import triple\nprint(triple(3))\n",
            "tests/test_triple.py": "from lib.maths import triple\nassert triple(4)==12\n",
            "ui/button.ts": "export function submit() {}\n",
            "ui/panel.tsx": "import {submit} from './button.js'\n",
            "ui/panel.test.ts": "const Button = require('./button');\n",
            ".env": "SECRET=sample",
        }.items():
            location = self.root / path
            location.parent.mkdir(exist_ok=True)
            location.write_text(content)
        self.opts = SimpleNamespace(mode="code", runtime="portable", keys=Keys(), provider="local",
                                    port=1234, model="fake", test=["python", "tests/test_triple.py"],
                                    no_save=True, include_untracked=False, repo=self.root, steps=5)
        self.output = self.enterContext(redirect_stdout(StringIO()))
        self.chat = Session(self.opts)
        self.chat.refresh()
        self.work = self.chat.work
        self.tools = Tools(self.work, "code")
        self.edit = {"path": "lib/maths.py", "old": "return x", "new": "return 3*x"}
        self.edit2 = {"path": "main.py", "old": "triple(3)", "new": "triple(6)"}

    def batch(self, *edits):
        return json.loads(self.tools.call("cog_batch", {"edits": list(edits)}))

    def test_two_files_are_one_approved_proposal(self):
        self.assertIn("result", self.batch(self.edit, self.edit2))
        self.assertIn("3*x", self.work.edits["lib/maths.py"])
        self.assertNotIn("3*x", (self.root/"lib/maths.py").read_text())
        self.assertEqual(len(self.chat.changes.apply(self.work)), 2)
        with patch("cogbot.changes.authorize") as approval:
            self.chat.changes.undo(self.work)
            approval.assert_called_once()
        self.assertIn("return x\n", (self.root/"lib/maths.py").read_text())
        self.assertIn("triple(3)", (self.root/"main.py").read_text())

    def test_last_failure_restores_prior_overlay(self):
        self.work.edit("main.py", "print", "display")
        before = self.work.edits.copy()
        for bad in [dict(self.edit2, new="("), dict(self.edit2, old="missing"),
                    dict(self.edit2, path="../bad"), dict(self.edit2, new="io.run()"),
                    dict(self.edit2, path=".env"), {"unexpected": 3}, None]:
            self.assertIn("error", self.batch(self.edit, bad))
            self.assertEqual(self.work.edits, before)

    def test_batch_validated_only_at_end(self):
        self.assertIn("result", self.batch(dict(self.edit, new="return (3*x"),
                      dict(self.edit, old="(3*x", new="(3*x)")))
        self.assertIn("error", self.batch(*([self.edit] * 13)))

    def test_read_only_never_mutates(self):
        for mode in ("plan", "review"):
            tools = Tools(self.work, mode)
            self.assertNotIn("cog_batch", tools.schemas)
            self.assertIn("error", tools.call("cog_batch", {"edits": [self.edit]}))
        self.assertFalse(self.work.edits)

    def test_static_errors(self):
        with self.assertRaisesRegex(ValueError, "initializer"):
            focus.check_python("a.py", "", "class X:\n def __init__(self): yield 1")
        focus.check_python("a.py", "", "class X:\n def __init__(self):\n  def inner(): yield 2")
        with self.assertRaises(ValueError):
            focus.check_python("a.py", "", "return 1")
        with self.assertRaisesRegex(ValueError, "Unbound"):
            focus.validate_imports("x.py", "", "def f(): return abc.calculate()")
        focus.validate_imports("x.py", "", "def f(abc): return abc.calculate()")
        focus.validate_imports("x.py", "", "import abc\ndef f(): return abc.calculate()")

    def test_static_impact_and_cache(self):
        idx = self.work.index()
        info = idx.dependencies().neighbors("lib/maths.py")
        self.assertIn("main.py", info["Imported by"])
        self.assertIn("lib/__init__.py", info["Imported by"])
        self.assertEqual(info["Tests"], ["tests/test_triple.py"])
        self.assertEqual(idx.dependencies().neighbors("ui/button.ts")["Tests"], ["ui/panel.test.ts"])
        self.assertIn("ui/panel.tsx", idx.dependencies().reverse["ui/button.ts"])
        self.assertNotIn(".env", idx.dependencies().forward)
        with patch("cogbot.dependencies.imports", side_effect=AssertionError("cold scan")):
            self.work.index().dependencies()
        self.work.edit("main.py", "lib.maths", "other")
        self.assertNotIn("main.py", self.work.index().dependencies().reverse["lib/maths.py"])
        self.work.edits.clear()
        self.assertIn("main.py", self.work.index().dependencies().reverse["lib/maths.py"])

    def test_context_includes_test_and_caller(self):
        self.chat.handle("/context fix triple")
        self.chat.handle("/impact lib/maths.py")
        text = self.output.getvalue()
        for expected in ("def triple", "assert triple", "print(triple", "tests/test_triple.py"):
            self.assertIn(expected, text)
        self.assertNotIn("SECRET", text)

    def test_large_repo_bound(self):
        for n in range(1050):
            self.work.base[f"thing_{n}.py"] = f"def irrelevant{n}(): pass\n"
        self.work.base["big.py"] = "# long\n"*5000 + "def distinctive_name(): return 22\n"
        source = focus.snippets(self.work, "fix distinctive_name")
        self.assertIn("return 22", source)
        self.assertLessEqual(len(source), 5000)
        self.assertEqual(self.work.index().changed, 0)

    def test_structured_validator_scope(self):
        paths = ("lib/maths.py", "main.py")
        task = "Edit lib/maths.py and main.py"
        self.assertEqual(proposals.required_paths(task, paths), paths)
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            proposals.accept(self.tools, json.dumps(dict(edits=[self.edit])), paths, paths)
        with self.assertRaisesRegex(ValueError, "schema"):
            proposals.accept(self.tools, json.dumps(dict(edits=[self.edit2])), paths[:1])
        self.assertFalse(self.work.edits)

    def test_structured_retry_after_mismatch(self):
        errors = json.dumps({"edits": [dict(self.edit, old="not there")]})
        with patch.object(native, "run_agent", side_effect=[errors, json.dumps({"edits": [self.edit]})]) as run:
            result = native.structured(object, self.tools, self.opts, "task", set(), ["lib/maths.py"])
        self.assertIn("Staged", result)
        self.assertIn("No exact match", run.call_args.args[3])
        self.assertEqual(run.call_count, 2)

    def test_follow_up_only_for_direct_edits(self):
        for text in ("Explain triple", "Plan only", "Fix x without editing any files", "Fix it if needed",
                     "Edit y. Do not modify anything.", "Edit y?", "What changes would you make?"):
            self.assertFalse(proposals.retryable(text, "I'd change this"))
        for answer in ("I cannot edit it", "Already implemented", "Please confirm", "Changes denied"):
            self.assertFalse(proposals.retryable("Fix x", answer))
        self.assertTrue(proposals.retryable("Fix triple", "I changed the function."))

    def test_portable_recovers_from_claim(self):
        replies = [{"role":"assistant", "content":"I fixed the function."},
                   {"role":"assistant", "tool_calls":[{"id":"abc","function":{
                       "name":"cog_edit","arguments": json.dumps(self.edit)}}]},
                   {"role":"assistant", "content":"Proposed."}]
        with patch.object(engine, "request", side_effect=replies) as api:
            self.chat.ask("Fix triple")
        self.assertEqual(api.call_count, 3)
        second = api.call_args_list[1].args[2]
        self.assertNotIn("cog_test", str(second["tools"]))
        self.assertIn("No new changes", str(second["messages"]))
        self.assertIn("3*x", self.work.edits["lib/maths.py"])

    def test_one_retry_max_and_step_ceiling(self):
        for budget, expected in [(1, 1), (4, 2)]:
            self.opts.steps = budget
            with patch.object(engine, "request", return_value={"role":"assistant","content":"Updated it"}) as api:
                self.chat.ask("Update triple")
                self.assertEqual(api.call_count, expected)
        self.assertFalse(self.work.edits)

    def test_solve_retests_after_baseline_success(self):
        def agent(tools, opts, task):
            self.assertTrue(tools.files_only and opts.repairing)
            self.assertNotIn("cog_test", tools.schemas)
            self.assertIn("result", tools.call("cog_edit", self.edit))
            return "Proposed"
        with patch.object(runner, "authorize") as approval, patch.object(engine, "portable", side_effect=agent), \
                patch.object(runner, "execute", return_value=(0, "ok")) as execute:
            self.chat.handle("/solve Change the multiplier")
        self.assertEqual(execute.call_count, 2)
        approval.assert_called_once()
        self.assertNotIn("3*x", (self.root/"lib/maths.py").read_text())

    def test_approved_repair_protects_tests_and_prior_edits(self):
        self.tools.guard_tests = tuple(self.opts.test)
        blocked = dict(path="tests/test_triple.py", old="12", new="4")
        self.assertIn("protected", self.batch(self.edit, blocked)["error"])
        self.assertFalse(self.work.edits)

    def test_no_authorization_no_model_no_tests(self):
        with patch.object(runner, "authorize", side_effect=ValueError("declined")), \
                patch.object(engine, "portable") as model, patch.object(runner, "execute") as run:
            with self.assertRaisesRegex(ValueError, "declined"):
                self.chat.handle("/solve Correct triple")
            model.assert_not_called()
            run.assert_not_called()

    def test_traceback_uses_only_overlay(self):
        self.batch(self.edit)
        text = runner.failure_context(self.work, 'File "/work/lib/maths.py", line 2\nFile "../.env", line 1')
        self.assertIn("3*x", text)
        self.assertNotIn("SECRET", text)

    def test_review_uses_actual_proposal(self):
        one = dict(self.edit, new="return x + x")
        fix = dict(self.edit, old=one["new"])
        replies = [json.dumps({"edits": [item]}) for item in (one, fix)]
        with patch.object(native, "run_agent", side_effect=replies) as run:
            answer = native.structured(object, self.tools, self.opts, "task", set(), [self.edit["path"]],
                                       task="Edit lib/maths.py to triple x")
            self.assertIn("return x + x", run.call_args.args[3])
            self.assertIn("follow-up correction", answer)
        self.assertIn("3*x", self.work.edits["lib/maths.py"])

    def test_review_failure_keeps_first_stage(self):
        for review in [RuntimeError("offline"), "invalid", '{"edits":[]}',
                       json.dumps({"edits": [dict(self.edit, old="return 3*x", new="return x")]})]:
            self.work.edits.clear()
            with patch.object(native, "run_agent", side_effect=[json.dumps({"edits":[self.edit]}), review]):
                native.structured(object, self.tools, self.opts, "task", set(), [self.edit["path"]],
                                  task="Edit lib/maths.py to triple x")
            self.assertIn("3*x", self.work.edits["lib/maths.py"])

    def test_one_step_omits_secondary_review(self):
        self.opts.steps = 1
        with patch.object(native, "run_agent", return_value=json.dumps({"edits":[self.edit]})) as model:
            native.structured(object, self.tools, self.opts, "task", set(), [self.edit["path"]],
                              task="Edit lib/maths.py to triple x")
            model.assert_called_once()

    def test_failed_verification_never_applies(self):
        calls = []
        def change(tools, opts, task):
            calls.append(task)
            old = "return x" if len(calls) == 1 else "return 3*x"
            new = "return 3*x" if len(calls) == 1 else "return x"
            tools.work.edit("lib/maths.py", old, new)
            return "Changed"
        with patch.object(runner, "authorize"), patch.object(engine, "portable", side_effect=change), \
                patch.object(runner, "execute", return_value=(1, "failed")) as check:
            self.chat.handle("/solve fix implementation")
            self.assertEqual(check.call_count, 2)
            self.assertIn("identical", calls[1])
            self.assertIn("3*x", self.chat.work.edits["lib/maths.py"])
            self.assertNotIn("3*x", (self.root/"lib/maths.py").read_text())

    def test_sensitive_test_output_stops_before_inference(self):
        with patch.object(runner, "authorize"), patch.object(engine, "portable") as model, \
                patch.object(runner, "execute", return_value=(1, "[sensitive output withheld]")):
            self.chat.handle("/solve update implementation")
            model.assert_not_called()
