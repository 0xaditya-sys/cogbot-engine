"""Integration checks for file ownership, review, repair and cross-module contracts."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cogbot import autonomy, contracts, engine, jobs, parallel, runner
from cogbot.credentials import Keys
from cogbot.shell import Session
from cogbot.tools import Tools
from cogbot.workspace import Workspace


def step(i, path):
    return dict(ids=[i], action="Set constant", files=[path], check="Read constant")


class Parallel(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.root = self.home / "repo"
        self.root.mkdir()
        self.files = {"a.py": "A = 1\n", "b.py": "B = 1\n", "facade.py": "from a import A\n",
                      "read.py": "from facade import A\n", "test_a.py": "assert True\n"}
        for p, src in self.files.items():
            (self.root / p).write_text(src, encoding="utf-8")
        self.work = Workspace(self.root)
        self.opts = SimpleNamespace(repo=self.root, include_untracked=False, keys=Keys(), model="demo",
                                    provider="local", runtime="portable", history=[], steps=5, port=1234,
                                    mode="code", test=["python", "test_a.py"], no_save=False)
        self.plan = [step(1, "a.py"), step(2, "b.py")]

    def test_independence_and_barriers(self):
        for path in ("a.py", "read.py", "facade.py", "test_a.py", "missing.py"):
            pair = [step(1, "a.py"), step(2, path)]
            self.assertEqual(parallel.wave(self.work, pair, ()), 1)
            self.assertEqual(parallel.wave(self.work, pair[::-1], ()), 1)
        self.assertEqual(parallel.wave(self.work, self.plan, ()), 2)
        self.assertEqual(parallel.wave(self.work, self.plan, ("b.py",)), 1)
        self.assertEqual(parallel.wave(self.work, [step(1, "a.py"), step(1, "b.py")], ()), 1)
        ordered = autonomy.dependency_order([step(2, "read.py"), step(1, "a.py")], self.work)
        self.assertEqual(ordered[0]["ids"], [1])

    def test_file_scope_rolls_back_whole_batch(self):
        tools = Tools(self.work, "code")
        tools.write_scope = {"a.py"}
        output = tools.call("cog_batch", {"edits": [
            dict(path=p, old="1", new="2") for p in ("a.py", "b.py")]})
        self.assertIn("assignment", output)
        self.assertFalse(self.work.edits)

    def test_two_concurrent_editors_then_one_test_and_review(self):
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        session = Session(self.opts)
        session.refresh()
        barrier = Barrier(2)

        def fake(tools, opts, prompt):
            if opts.mode == "plan":
                if prompt.startswith(autonomy.PLAN):
                    return json.dumps(self.plan)
                return json.dumps([dict(id=i, path=p, evidence="L1", met=True, reason="value")
                                   for i, p in enumerate(["a.py", "b.py"], 1)])
            barrier.wait(timeout=5)
            self.assertTrue(tools.files_only)
            path, = tools.write_scope
            self.assertFalse(tools.work.edits)
            self.assertIn("result", tools.call("cog_edit", dict(path=path, old="1", new="2")))
            return "done"

        with patch.object(runner, "authorize") as confirm, patch.object(
                engine, "portable", side_effect=fake), patch.object(runner, "execute", return_value=(0, "")) as test:
            session.handle("/parallel Update a.py. Update b.py.")
        confirm.assert_called_once()
        test.assert_called_once()
        # Verify the original line endings survive on every host.
        self.assertEqual(session.work.edits, {p: self.work.base[p].replace("1", "2")
                                              for p in ("a.py", "b.py")})
        state = jobs.load(next(jobs.directory(session.work).glob("*.json")))
        self.assertEqual(state["status"], "ready")
        self.assertEqual(state["waves"], [[1, 2]])
        self.assertEqual((self.root / "a.py").read_text(), "A = 1\n")

    def test_atomic_rejection(self):
        self.work.edits["other"] = "pending"
        for result in [{}, {"a.py": "x"}, {"test_a.py": "x"}, {"b.py": "def ?"}, ValueError("failed")]:
            with patch.object(parallel, "editor", side_effect=[{"a.py": "A = 3\n"}, result]):
                with self.assertRaises(ValueError):
                    parallel.implement(self.work, self.opts, self.plan, "request", lambda: None)
            self.assertEqual(self.work.edits, {"other": "pending"})

    def test_merge_rechecks_contracts(self):
        self.work.base["a.py"] = "def f(): return 1\n"
        self.work.base["use.py"] = "from a import f\nf()\n"
        with patch.object(parallel, "editor", side_effect=[{"a.py": "def f(x): return x\n"}, {"b.py": "B = 2\n"}]):
            with self.assertRaisesRegex(ValueError, "incompatible"):
                parallel.implement(self.work, self.opts, self.plan, "task", lambda: None)
        self.assertFalse(self.work.edits)

    def test_cancellation_rolls_back_merged_batch(self):
        with patch.object(parallel, "editor", side_effect=[{"a.py": "A = 2\n"}, {"b.py": "B = 2\n"}]):
            from unittest.mock import Mock
            with self.assertRaises(KeyboardInterrupt):
                parallel.implement(self.work, self.opts, self.plan, "task", Mock(side_effect=[None, KeyboardInterrupt]))
        self.assertFalse(self.work.edits)

    def test_reexported_signatures_and_renamed_imports(self):
        self.work.base.clear()
        self.work.base.update({"lib/value.py": "def convert(x): return x\n",
                               "lib/__init__.py": "from .value import convert as change\n",
                               "service.py": "from lib import change as emit\n",
                               "cli.py": "from service import emit\nemit(5)\n"})
        self.work.edit("lib/value.py", "convert(x)", "convert(x, *, scale)")
        self.assertIn("cli.py calls emit", " ".join(contracts.broken(self.work)))
        self.work.edit("cli.py", "emit(5)", "emit(5, scale=1)")
        self.assertFalse(contracts.broken(self.work))

    def test_general_repair_cannot_silently_remove_delegation(self):
        self.work.base.clear()
        self.work.base.update({"pricing.py": "def charge(n):\n    return n\n",
                               "sale.py": "import pricing\ndef invoice(n):\n    return pricing.charge(n)\n"})
        goal = "Update invoice. The helper doubles units. The public wrapper adds one."
        self.work.edit("pricing.py", "return n", "return 2*n")
        self.assertIn("Missing requested behavior", " ".join(autonomy.checks(self.work, goal)))
        self.work.edit("sale.py", "pricing.charge(n)", "2*n+1")
        self.assertIn("delegate", " ".join(autonomy.checks(self.work, goal)))
        self.work.edit("sale.py", "2*n+1", "pricing.charge(n)+1")
        self.assertFalse(autonomy.checks(self.work, goal))

    def test_rollback_when_failing_test_swaps(self):
        state = dict(goal="Update a.py", requirements=["Update a.py"], plan=self.plan[:1], cursor=0)
        seen = []
        def infer(work, opts, mode, prompt, goal):
            if mode == "plan":
                return "[]"
            seen.append(work.edits.copy())
            if len(seen) <= 2:
                work.edits["a.py"] = "A = %d\n" % (len(seen)+1)
            return "done"
        with patch.object(autonomy, "infer", side_effect=infer), patch.object(
                runner, "execute", side_effect=[(1, "FAILED x.py::test_one"), (1, "FAILED x.py::test_two")]):
            autonomy.execute(self.work, self.opts, state, lambda: None, lambda: None)
        self.assertEqual(seen[-1], {"a.py": "A = 2\n"})
        self.assertEqual(state["edits"], seen[-1])

    def test_named_large_files_get_bounded_planning_context(self):
        from cogbot import proposals
        self.work.base["library/model.py"] = "# unrelated\n"*1000 + "def parse(x):\n    return x\n"
        self.work.base["library/__init__.py"] = "from .model import parse\n"
        task = ("Update library/model.py to add is_valid using parse. "
                "Update library/__init__.py to re-export is_valid.")
        paths, source = proposals.targeted_context(self.work, task)
        self.assertEqual(paths, ("library/model.py", "library/__init__.py"))
        self.assertIn("def parse", source)
        self.assertIn("from .model import parse", source)
        self.assertNotIn("unrelated", source)
        self.opts.provider = "ollama"
        self.opts.runtime = "hermes"
        with patch.object(engine, "hermes", return_value="[]") as model:
            autonomy.infer(self.work, self.opts, "plan", autonomy.PLAN, task)
            self.assertEqual(model.call_args.args[1].target_context, (paths, source))
        self.assertIsNone(proposals.targeted_context(self.work, task.replace("parse.", "unknown.")))
        self.assertIsNone(proposals.targeted_context(self.work, task + " Read b.py."))
        self.assertIsNone(proposals.targeted_context(self.work, "Update test_a.py."))

    def test_parallel_merge_preserves_mixed_file_conventions(self):
        self.work.base.update({"a.py": "A = 1\r\n", "b.py": "B = 1\n"})
        expected = {"a.py": "A = 2\r\n", "b.py": "B = 2\n"}
        with patch.object(parallel, "editor", side_effect=[{k: v} for k, v in expected.items()]):
            parallel.implement(self.work, self.opts, self.plan, "task", lambda: None)
        self.assertEqual(self.work.edits, expected)

    def test_first_proposal_supplies_call_and_review_sees_expanded_source(self):
        from cogbot import native, coordinated
        self.work.base.clear()
        self.work.base.update({"pricing.py": "def charge(n):\n    return n\n",
                               "sale.py": "import pricing\ndef invoice(n):\n    return pricing.charge(n)\n"})
        goal = "Update invoice. The helper triples units. The public wrapper adds one."
        self.opts.remaining_steps = 1
        candidate = json.dumps(dict(implementation="return n * 2", caller="result + 1"))
        check = json.dumps(dict(input="2", expected="6", observed="4",
                                implementation="return n * 3", caller=""))
        with patch.object(native, "run_agent", side_effect=[candidate, check]) as model:
            native.structured(object, Tools(self.work, "code"), self.opts, "", set(),
                              tuple(self.work.base), task=goal)
        self.assertEqual(model.call_count, 2)
        self.assertEqual(model.call_args_list[0].args[4], coordinated.TRANSFORM)
        self.assertIn("result = pricing.charge(n)", model.call_args_list[1].args[3])
        self.assertIn("return n * 3", self.work.edits["pricing.py"])
        self.assertIn("return result + 1", self.work.edits["sale.py"])
        self.assertEqual(self.work.edits["sale.py"].count("pricing.charge(n)"), 1)
