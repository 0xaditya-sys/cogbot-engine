"""Release gates for refactoring, recovery, model roles and larger projects."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from cogbot import autonomy, changes, contracts, engine, jobs, project, refactor, runner, sessions, workspace
from cogbot.credentials import Keys
from cogbot.dashboard_api import Dashboard
from cogbot.shell import Session
from cogbot.tools import Tools


class Release(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.root = self.home / "work"
        self.root.mkdir()
        self.opts = SimpleNamespace(repo=self.root, model="editor", review_model="critic",
                                    provider="local", keys=Keys(), mode="code", steps=5, port=1234,
                                    include_untracked=False, no_save=False, resume=None,
                                    runtime="portable", test=None, task_minutes=30, rounds=5)
        self.data = {"price.py": "def total(n: int): return n\n",
                     "store.py": "from price import total as amount\ndef bill(): return amount(2)\n"}
        self.work = self.make(self.data)
        self.ops = changes.Changes(self.opts)

    def make(self, data):
        for path, body in data.items():
            p = self.root / path
            p.parent.mkdir(exist_ok=True, parents=True)
            p.write_bytes(body.encode())
        return workspace.Workspace(self.root)

    def test_move_rewrites_imports_then_undo(self):
        w = self.work
        response = Tools(w,"code").call("cog_move", {"path":"price.py","destination":"catalog/rates.py"})
        self.assertIn("result", response)
        self.assertNotIn("price.py", w.files())
        self.assertIn("from catalog.rates import total", w.files()["store.py"])
        self.assertFalse(contracts.findings(w))
        self.assertIn("+++ /dev/null", "".join(w.diff()))
        self.assertIn("D1", autonomy.changed_lines(w)["price.py"])
        key = sessions.save(w,self.opts,None,[dict(role="user",content="move"),dict(role="assistant",content="ok")])
        new = workspace.Workspace(self.root)
        sessions.restore(new,self.opts,key)
        self.assertEqual(w.edits, new.edits)
        self.ops.apply(new)
        assert not (self.root/"price.py").exists()
        with patch.object(changes,"authorize"):
            self.ops.undo(new)
        self.assertEqual(workspace.Workspace(self.root).base,self.data)

    def test_move_across_typescript_directories(self):
        w = self.make({"lib/a.ts":'import {v} from "./v";\nexport const a=v;\n',
                       "lib/v.ts":"export const v=1;\n","app.ts":'export {a} from "./lib/a";\n'})
        refactor.move(w,"lib/a.ts","api/x.ts")
        self.assertIn("../lib/v", w.files()["api/x.ts"])
        self.assertIn("./api/x", w.files()["app.ts"])
        self.assertFalse(contracts.findings(w))

    def test_delete_in_use_blocked_and_guarded_tests(self):
        w = self.make({"test_bill.py":"from price import total\n"})
        t = Tools(w,"code")
        t.guard_tests = ("pytest",)
        for path, dest in (("price.py","rates.py"),("test_bill.py",""),("store.py","../escape.py")):
            self.assertIn("error", t.call("cog_move", dict(path=path,destination=dest)))
            self.assertFalse(w.edits)
        w.remove("price.py")
        self.assertTrue(contracts.findings(w))
        with self.assertRaisesRegex(ValueError,"removed"):
            self.ops.apply(w)

    def test_hard_kill_and_recovery(self):
        # A real child exits after publishing one file but before replacing the next.
        script = """
import os,sys
from pathlib import Path
from types import SimpleNamespace
from cogbot import changes,workspace
from cogbot.credentials import Keys
Path.home = classmethod(lambda cls: Path(sys.argv[1]))
w = workspace.Workspace(sys.argv[2])
w.edit('price.py','return n','return n+1')
w.edit('store.py','amount(2)','amount(3)')
replace = os.replace
def fail(a,b):
    if Path(b).name=='store.py':
        os._exit(49)
    return replace(a,b)
os.replace=fail
changes.Changes(SimpleNamespace(keys=Keys(),provider='local')).apply(w)
"""
        proc = subprocess.run([sys.executable,"-c",script,str(self.home),str(self.root)],
                              cwd=Path(__file__).resolve().parents[2],timeout=15)
        self.assertEqual(proc.returncode,49)
        self.assertIn("n+1", (self.root/"price.py").read_text())
        self.assertTrue(self.ops.journal(self.work).exists())
        with patch.object(changes,"authorize"):
            self.ops.undo(self.work,True)
        self.assertEqual((self.root/"price.py").read_text(),self.data["price.py"])
        self.assertFalse(self.ops.journal(self.work).exists())
        self.assertEqual(set(p.name for p in self.root.iterdir()),set(self.data))

    def test_recovery_rejects_external_writes(self):
        w = self.work
        w.remove("store.py")
        key = self.ops.save(w)
        self.ops.journal(w).write_text(key)
        (self.root/"store.py").write_text("third party")
        with self.assertRaisesRegex(ValueError,"changed"):
            self.ops.undo(w,True)

    def test_cache_restart_and_invalidation(self):
        session = Session(self.opts)
        session.refresh()
        session.work.index()
        session.refresh(force=True)
        self.assertEqual(session.work.index().catalog.hits,2)
        (self.root/"store.py").write_text("def changed(): pass")
        session.refresh(force=True)
        idx = session.work.index()
        self.assertEqual(idx.catalog.hits,1)
        self.assertTrue(idx.calls().lookup("changed"))
        self.opts.no_save = True
        session.refresh(force=True)
        self.assertIsNone(session.work.index().catalog.folder)

    def test_deferred_file_refresh_and_secret_exclusion(self):
        with patch.object(workspace,"MAX_TOTAL",4):
            w = self.make({"secret.py": 'password = "never expose this"\n'})
            self.assertEqual(w.deferred,2)
            self.assertNotIn("secret.py",w.files())
            self.assertEqual(w.files()["store.py"],self.data["store.py"])
            (self.root/"price.py").write_text("changed")
            with self.assertRaisesRegex(ValueError,"Refresh"):
                w.files()["price.py"]

    def test_monorepo_and_cross_language_route(self):
        w = self.make({"web/lib/package.json":'{"name":"@demo/lib","source":"src/index.ts"}',
                       "web/lib/src/index.ts":'export const x=fetch("/pricing")',
                       "web/ui.ts":'import { x } from "@demo/lib";',
                       "api.py":'@app.get("/pricing")\ndef get(): return 1\n'})
        graph = w.index().dependencies()
        self.assertIn("web/ui.ts",graph.describe("api.py"))
        w.edit("api.py","/pricing","/rates")
        self.assertIn("removed endpoint",str(contracts.findings(w)))

    def test_cross_file_types(self):
        self.work.edit("price.py","int","str")
        self.assertIn("expected str",str(contracts.findings(self.work)))

    def test_auto_detect_and_guard_environment(self):
        w = self.make({"test_store.py":"from store import bill\ndef test_a(): assert bill()==2"})
        self.assertEqual(project.command(w),["python","-m","pytest","-q"])
        w.edit("price.py","return n","return n+1")
        self.assertEqual(project.targeted(w,project.command(w))[-1],"test_store.py")
        self.assertTrue(project.environment_problem("No module named pytest"))
        with self.assertRaises(ValueError):
            project.options(SimpleNamespace(rounds=100))

    def test_beyond_six_steps(self):
        tasks = ["Fix item " + str(i) for i in range(15)]
        self.assertEqual(len(autonomy.plan("[]",tasks,self.work)),15)

    def test_docker_baseline_targeted_full_and_reviewer(self):
        self.make({"test_store.py":"from store import bill\ndef test_a(): assert bill()==3"})
        self.opts.test = ["auto"]
        chat = Session(self.opts)
        chat.refresh()
        models = []
        def model(tools, opt, prompt):
            models.append(opt.model)
            if prompt.startswith(autonomy.PLAN):
                return '[]'
            if prompt.startswith(autonomy.REVIEW):
                self.assertNotIn("cog_edit",tools.schemas)
                return '[{"id":1,"path":"price.py","evidence":"L1","reason":"increment","met":true}]'
            tools.work.edit("price.py","return n","return n+1")
            return "done"
        with patch.object(engine,"portable",side_effect=model), patch.object(runner,"authorize"), patch.object(
                runner,"execute",side_effect=[(1,"FAILED test_store.py::test_a"),(0,"ok"),(0,"ok")]) as run:
            chat.handle("/auto Increment the price")
        self.assertEqual(run.call_count,3)
        self.assertEqual(models,["editor","editor","critic"])
        state=jobs.load(next(jobs.directory(chat.work).glob("*.json")))
        self.assertEqual(state["status"],"ready")
        self.assertEqual([r["phase"] for r in state["verification"]],["baseline","targeted","full"])
        self.assertEqual((self.root/"price.py").read_text(),self.data["price.py"])

    def test_desktop_options_and_move(self):
        app = Dashboard(self.opts)
        self.addCleanup(app.close)
        app.perform("configure",dict(text="pytest",image="dev:1",options={"rounds":8,"test_timeout":450}))
        self.assertEqual(app.session.work.test_timeout,450)
        self.assertEqual(app.state()["options"]["rounds"],8)
        app.perform("move",dict(path="price.py",text="rates.py",original=sessions.digest(self.data["price.py"])))
        self.assertIn("rates.py",app.state()["files"])
        self.assertTrue(any(item["removed"] for item in app.state()["diff"]))

    def test_verified_runner_keeps_paths_and_test_configuration(self):
        from cogbot.bench import verified
        def git(*args):
            return subprocess.check_output(["git","-C",self.root,*args],text=True)
        git("init","-q")
        git("add",".")
        git("-c","user.name=CI","-c","user.email=ci@example.invalid","commit","-qm","baseline")
        refactor.move(self.work,"price.py","newprice.py")
        diff = verified.prediction_patch(self.work,git)
        for path in ("price.py","store.py","newprice.py"):
            self.assertIn(path,diff)
        manifest=dict(tasks=[dict(repo="demo/x")])
        suites=self.home/"checks.json"
        suites.write_text('{"demo/x":{"image":"demo:v1","command":["pytest","-q"]}}')
        self.assertEqual(verified.load_suites(suites,manifest)["demo/x"]["command"],["pytest","-q"])
        suites.write_text('{"demo/x":{"image":"demo:v1","command":"pytest -q"}}')
        with self.assertRaises(ValueError):
            verified.load_suites(suites,manifest)

    def test_package_boundaries_and_node_target_selection(self):
        w = self.make({"client/package.json":'{"dependencies":{"react":"1"},"scripts":{"test":"node --test"}}',
                       "client/app.js":"export const v=1;",
                       "client/app.test.js":"import {v} from './app.js';",
                       "service/requirements.txt":"fastapi==1.0\n"})
        hints = project.analyze(w.base)
        self.assertEqual(hints["architecture"],["multi-package","web client","web service"])
        w.edit("client/app.js","v=1","v=2")
        self.assertEqual(project.targeted(w,["node","--test"]),["node","--test","./client/app.test.js"])

    def test_noop_replan_preserves_requirements(self):
        state=dict(goal="Increment price",requirements=["Increment price"],options=project.options(self.opts),
                   edits={},cursor=0,issues=[],plan=[],review=[],test=None)
        calls=[]
        def ask(work,opts,mode,prompt,goal):
            if mode=="code":
                calls.append(prompt)
                if len(calls)==2:
                    work.edit("price.py","return n","return n+1")
                return "done"
            if prompt.startswith(autonomy.REVIEW):
                return '[{"id":1,"path":"price.py","evidence":"L1","reason":"increment","met":true}]'
            return '[]'
        with patch.object(autonomy,"infer",side_effect=ask):
            autonomy.execute(self.work,self.opts,state,lambda:None,lambda:None)
        self.assertEqual(len(state["replans"]),1)
        self.assertEqual(state["status"],"untested")
        self.assertEqual(len(calls),2)
        self.assertEqual(state["requirements"],["Increment price"])

    def test_zero_baseline_and_environment_stop_before_edit(self):
        self.opts.test=["python","-m","pytest"]
        for msg in ("No module named pytest","no tests ran in 0.2s"):
            state=dict(goal="Fix price",requirements=["Fix price"],options=project.options(self.opts),
                       edits={},cursor=0,issues=[],plan=[],review=[],test=None)
            with patch.object(autonomy,"infer") as model, patch.object(
                    runner,"execute",return_value=(1 if "module" in msg else 0,msg)):
                autonomy.execute(self.work,self.opts,state,lambda:None,lambda:None)
            self.assertEqual(state["status"],"needs-review")
            model.assert_not_called()

    def test_duplicate_failed_patch_gets_one_alternate_edit(self):
        self.opts.test=["python","check.py"]
        state=dict(goal="Increment",requirements=["Increment"],options=project.options(self.opts),
                   edits={},cursor=0,issues=[],plan=[],review=[],test=None)
        alternate=[]
        def infer(w,opts,mode,prompt,goal):
            if mode=="code":
                if prompt.startswith("Repair the failing proposal"):
                    alternate.append(prompt)
                    w.edit("price.py","n+2","n+1")
                elif not w.edits:
                    w.edit("price.py","return n","return n+2")
            if prompt.startswith(autonomy.REVIEW):
                return '[{"id":1,"met":true,"path":"price.py","evidence":"L1","reason":"increment"}]'
            return "[]"
        with patch.object(autonomy,"infer",side_effect=infer), patch.object(
                runner,"execute",side_effect=[(1,"old"),(1,"AssertionError: result is 4"),(0,"ok")]):
            autonomy.execute(self.work,self.opts,state,lambda:None,lambda:None)
        self.assertEqual(state["status"],"ready")
        self.assertEqual(len(alternate),1)
        self.assertIn("result is 4",alternate[0])
        self.assertEqual(state["checks"],2)
