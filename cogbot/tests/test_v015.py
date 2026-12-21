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

    def test_rejected_merge_replays_serially(self):
        state = self.state()
        (self.root / "b.py").write_text("B = 1")
        self.work = Workspace(self.root)
        state.update(goal="Update a.py. Update b.py.", requirements=["Update a.py.", "Update b.py."], parallel=True)
        state["plan"].append(dict(files=["b.py"], ids=[2], action="B", check="B"))
        def infer(work, opts, mode, prompt, goal):
            if mode == "code":
                work.edit(("a.py", "b.py")[len(work.edits)], "1", "3")
            return json.dumps([dict(id=i, path=p, evidence="L1", reason="correct", met=True)
                               for i, p in enumerate(("a.py", "b.py"), 1)])
        with patch.object(autonomy, "infer", side_effect=infer), patch.object(
                parallel, "editor", side_effect=[{}, {}]), patch.object(runner, "execute", return_value=(0, "")):
            autonomy.execute(self.work, self.opts, state, lambda: None, lambda: None)
        self.assertTrue(state["serial_retry"])
        self.assertEqual(state["status"], "ready")
        self.assertEqual(set(state["edits"]), {"a.py", "b.py"})

    def test_ci_repair_is_bound_to_same_repo_clean_sha(self):
        from cogbot import pull_requests as pr
        self.init()
        self.git("remote", "add", "origin", "git@github.com:example/project.git")
        sha = self.git("rev-parse", "HEAD")
        row = dict(number=7, headRefOid=sha, isCrossRepository=True,
                   statusCheckRollup=[dict(name="test", conclusion="FAILURE")])
        session = SimpleNamespace(work=self.work, opts=self.opts)
        with patch.object(pr, "gh", return_value=[row]), patch.object(runner, "authorize"), patch.object(jobs, "handle") as handle:
            with self.assertRaises(ValueError):
                pr.repair(session)
            row.update(isCrossRepository=False, headRefOid="0"*40)
            with self.assertRaises(ValueError):
                pr.repair(session)
            row.update(headRefOid=sha)
            pr.repair(session)
            handle.assert_called_once()
            self.assertEqual(handle.call_args.kwargs["expected_head"], sha)
            self.assertEqual(handle.call_args.args[1], "/background")
            (self.root/"a.py").write_text("modified")
            with self.assertRaisesRegex(ValueError, "clean"):
                pr.repair(session)

    def test_draft_pr_decline_and_revision_guard(self):
        from cogbot import pull_requests as pr
        self.init()
        self.git("remote", "add", "origin", "https://github.com/user/example.git")
        ref = dict(object=dict(sha=self.git("rev-parse", "HEAD")))
        with patch.object(pr, "gh", return_value=ref) as gh, patch.object(
                runner, "authorize", side_effect=ValueError("declined")), self.assertRaisesRegex(ValueError, "declined"):
            pr.create(self.work, "Fix tests", "dev")
        self.assertEqual(gh.call_count, 1)
        with patch.object(pr, "gh", side_effect=[ref, {"object":{"sha":"old"}}]), patch.object(
                runner, "authorize"), self.assertRaisesRegex(ValueError, "Push"):
            pr.create(self.work, "Fix tests", "dev")
        with patch.object(pr, "gh", side_effect=[ref, ref, {"number":19}]) as gh, patch.object(
                runner, "authorize"):
            self.assertEqual(pr.create(self.work, "Fix tests", "dev"), 19)
            self.assertIn("draft=true", gh.call_args.args)

    def test_review_notes_test_output_and_invalidation(self):
        from cogbot.dashboard_api import Dashboard
        self.opts.repo, self.opts.resume = self.root, None
        app = Dashboard(self.opts)
        self.addCleanup(app.close)
        def action(name, **kw):
            return app.request(dict(action=name, rev=app.revision, **kw))["state"]
        action("configure", text="python check.py && python -m unittest", image="python:3.12-slim")
        self.assertTrue(runner.protected("check.py", self.opts.test))
        app.root.edit("a.py", "1", "3")
        state = action("comment", path="a.py", line=2, text="Use four")
        self.assertIn("A = 3", state["comments"][0]["context"])
        with patch.object(runner, "execute", return_value=(0, "ok")):
            self.assertTrue(action("verify")["verification"]["passed"])
        app.root.edit("a.py", "3", "4")
        self.assertIsNone(app.state()["verification"])
        self.assertEqual(app.state()["comments"], [])
        with self.assertRaises(ValueError):
            action("revise")

    def test_empty_test_discovery_cannot_pass(self):
        for output, expected in [("Ran 0 tests in 0.001s\nOK", 1), ("running 0 tests", 1),
                                 ("Ran 12 tests in 1s", 0), ("verified", 0)]:
            with patch.object(runner, "execute", return_value=(0, output)):
                self.assertEqual(runner.verify(self.work, self.opts.test)[0], expected)

    def test_ci_green_baseline_makes_no_speculative_edits(self):
        state = self.state()
        state.update(reproduce=True, plan=[])
        with patch.object(autonomy, "infer") as model, patch.object(
                runner, "execute", return_value=(0, "passed")):
            autonomy.execute(self.work, self.opts, state, lambda: None, lambda: None)
        model.assert_not_called()
        self.assertEqual(state["status"], "needs-review")
        self.assertFalse(self.work.edits)

    def test_ci_reproduction_feeds_failure_into_plan_and_retests(self):
        state = self.state()
        plan = state["plan"]
        state.update(reproduce=True, plan=[])
        def infer(work, opts, mode, prompt, goal):
            if prompt.startswith(autonomy.PLAN):
                self.assertIn("FAILED t.py::one", prompt)
                return json.dumps(plan)
            if mode == "code":
                work.edit("a.py", "1", "2")
                return "edited"
            return json.dumps([dict(id=1, path="a.py", evidence="L1", reason="fixed", met=True)])
        with patch.object(autonomy, "infer", side_effect=infer), patch.object(
                runner, "execute", side_effect=[(1, "FAILED t.py::one"), (0, "ok")]) as tests:
            autonomy.execute(self.work, self.opts, state, lambda: None, lambda: None)
        self.assertEqual(tests.call_count, 2)
        self.assertEqual(state["status"], "ready")
        self.assertNotIn("t.py::one", json.dumps(state))

    def test_personal_commands_are_data_only(self):
        from cogbot import extensions
        from unittest.mock import Mock
        config = self.home/".cogbot"/"commands.json"
        config.parent.mkdir(exist_ok=True)
        config.write_text(json.dumps({"audit": {"mode":"review", "prompt":"Review {{input}}"}}))
        session = Mock(opts=self.opts)
        extensions.invoke(session, "audit a.py")
        session.ask.assert_called_once_with("Review a.py")
        self.assertEqual(session.opts.mode, "review")
        config.write_text(json.dumps({"exec": {"mode":"shell", "prompt":"do not run"}}))
        with self.assertRaises(ValueError):
            extensions.commands(self.opts)

    def test_verified_manifest_and_grade_accounting(self):
        from cogbot.bench import verified
        manifest = json.loads(verified.FROZEN.read_text())
        cases = manifest["tasks"]
        self.assertEqual(len({c["instance_id"] for c in cases}), 100)
        self.assertEqual(len({c["repo"] for c in cases}), 10)
        self.assertEqual(sum(c["multiple"] for c in cases), 40)
        path = self.home/"predictions.jsonl"
        rows = [json.dumps(dict(instance_id=c["instance_id"], model_name_or_path="demo", model_patch="")) for c in cases]
        path.write_text("\n".join(rows))
        self.assertEqual(len(verified.read_predictions(path, manifest)), 100)
        path.write_text("\n".join(rows[:-1] + [rows[0]]))
        with self.assertRaises(ValueError):
            verified.read_predictions(path, manifest)
        with self.assertRaises(ValueError):
            verified.score(manifest, dict(resolved_ids=["other"], error_ids=[]))
        ids = [c["instance_id"] for c in cases]
        report = dict(submitted_ids=ids, resolved_ids=ids[:3], error_ids=ids[3:4],
                      unresolved_ids=ids[4:99], empty_patch_ids=ids[99:])
        self.assertEqual(verified.score(manifest, report)["resolved"], 3)
        for change in (dict(submitted_ids=ids[:-1]), dict(empty_patch_ids=[]),
                       dict(error_ids=ids[:4])):
            with self.assertRaises(ValueError):
                verified.score(manifest, dict(report, **change))
