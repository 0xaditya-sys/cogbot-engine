"""Regression coverage for isolated workers, contracts and reviewed checkpoints."""
import concurrent.futures
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cogbot import autonomy, changes, contracts, jobs, parallel, runner
from cogbot.credentials import Keys
from cogbot.isolation import isolated
from cogbot.workspace import Workspace


class Project(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.root = self.home / "source"
        self.root.mkdir()
        (self.root / "a.py").write_bytes(b"A = 1\n")
        (self.root / "b.py").write_bytes(b"from a import A\nB = A\n")
        self.work = Workspace(self.root)
        self.opts = SimpleNamespace(provider="local", port=1234, model="fixture", runtime="portable",
                                    mode="code", steps=3, test=["python", "check.py"], keys=Keys(),
                                    include_untracked=False, no_save=False)

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.root, *args], text=True).strip()

    def init(self):
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("-c", "user.name=Tests", "-c", "user.email=tests@example.invalid", "commit", "-qm", "base")
        self.work = Workspace(self.root)

    def test_nested_git_trees_preserve_dirty_snapshot_and_cleanup_on_error(self):
        (self.root / ".env").write_text("excluded")
        self.init()
        (self.root / "a.py").write_bytes(b"A = 7\n")
        self.work = Workspace(self.root)
        status = self.git("status", "--porcelain")
        with self.assertRaisesRegex(RuntimeError, "stop"):
            with isolated(self.work) as parent, isolated(parent) as child:
                self.assertEqual(len({self.root, parent.root, child.root}), 3)
                self.assertEqual((child.root / "a.py").read_bytes(), b"A = 7\n")
                self.assertFalse((child.root / ".env").exists())
                self.assertEqual(changes.revision(child)[1], self.git("rev-parse", "HEAD"))
                (child.root / "a.py").write_text("temporary")
                raise RuntimeError("stop")
        self.assertEqual((self.root / "a.py").read_bytes(), b"A = 7\n")
        self.assertEqual(status, self.git("status", "--porcelain"))
        self.assertEqual(self.git("worktree", "list", "--porcelain").count("worktree "), 1)

    def test_sibling_workers_have_different_git_roots(self):
        self.init()
        from threading import Barrier
        both = Barrier(2)
        def run(i):
            with isolated(self.work) as task:
                (task.root/"a.py").write_text(str(i))
                both.wait(timeout=12)
                self.assertEqual((task.root/"a.py").read_text(), str(i))
                return task.root
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            self.assertEqual(len(set(pool.map(run, range(2)))), 2)

    def test_stale_consumer_aborts_whole_apply(self):
        self.work.edit("a.py", "1", "2")
        self.work.edit("new.py", "", "x = 1")
        (self.root/"b.py").write_text("B = 42")
        with self.assertRaisesRegex(ValueError, "b.py"):
            changes.Changes(self.opts).apply(self.work)
        self.assertFalse((self.root/"new.py").exists())
        self.assertEqual((self.root/"a.py").read_bytes(), b"A = 1\n")

    def test_sibling_and_package_import_signatures(self):
        for spec in ("from . import price as p", "from pkg import price as p"):
            self.work.base.update({"pkg/price.py": "def fee(x): return x",
                                   "pkg/use.py": spec + "\np.fee(1)"})
            self.work.edits = {"pkg/price.py": "def fee(x, y): return x+y"}
            self.assertIn("incompatible", str(contracts.broken(self.work)))
            self.work.edits["pkg/use.py"] = spec + "\np.fee(1,2)"
            self.assertFalse(contracts.broken(self.work))

    def test_esm_reexport_and_alias(self):
        self.work.base.update({"src/p.ts": "export const tax = 2;",
                               "src/b.ts": "export {tax as rate} from './p.js';"})
        self.work.edits["src/p.ts"] = "export const fee = 2;"
        self.assertIn("missing tax", str(contracts.findings(self.work)))
        self.work.edits["src/b.ts"] = "export {fee as rate} from './p.js';"
        self.assertFalse(contracts.findings(self.work))

    def state(self):
        return dict(goal="Update a.py", requirements=["Update a.py"], cursor=0, edits={}, issues=[],
                    review=[], test=None, plan=[dict(files=["a.py"], ids=[1], action="Fix A", check="A")])

    def test_smaller_failure_set_cannot_introduce_new_regression(self):
        calls = []
        def infer(work, opts, mode, prompt, goal):
            if mode == "code":
                calls.append(work.edits.copy())
                if len(calls) < 3:
                    work.edits["a.py"] = str(len(calls)+1)
            return "[]"
        with patch.object(autonomy, "infer", side_effect=infer), patch.object(
                runner, "execute", side_effect=[(1, "FAILED t.py::one\nFAILED t.py::two"), (1, "FAILED t.py::new")]):
            autonomy.execute(self.work, self.opts, self.state(), lambda: None, lambda: None)
        self.assertEqual(calls[2], {"a.py": "2"})

    def test_dead_worker_preserves_best_failed_candidate(self):
        state = self.state()
        dest = jobs.path(self.work, "123456789abc")
        state.update(project=dest.parent.name, id=dest.stem, version=1, settings=jobs.settings(self.work, self.opts),
                     snapshot=jobs.snapshot(self.work), status="queued")
        jobs.save(dest, state, self.opts)
        def infer(work, opts, mode, prompt, goal):
            if mode == "code":
                work.edits["a.py"] = "A = 3" if work.edits else "A = 2"
            return "[]"
        with patch.object(autonomy, "infer", side_effect=infer), patch.object(
                runner, "execute", side_effect=[(1, "FAILED t.py::one"), RuntimeError("stopped")]), self.assertRaises(RuntimeError):
            jobs.run(self.work, self.opts, dest, state)
        stored = jobs.load(dest)
        self.assertEqual((stored["status"], stored["test"], stored["edits"]), ("paused", 1, {"a.py": "A = 2"}))
