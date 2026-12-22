"""Cross-surface regressions for the stable integrations, with no paid API calls."""
from contextlib import redirect_stdout
from email.message import Message
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit
import urllib.request

from cogbot import agents, autonomy, changes, engine, forge, native, providers, remote, runner
from cogbot.credentials import Keys
from cogbot.dashboard_api import Dashboard
from cogbot.service import Service
from cogbot.sdk import Cogbot, CogbotError
from cogbot.tools import Tools
from cogbot.workspace import Workspace


class Integrations(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.root = self.home / "repo"
        self.root.mkdir()
        (self.root/"lib.py").write_bytes(b"def price(x):\n    return x\n")
        (self.root/"app.py").write_bytes(b"from lib import price\nprint(price(2))\n")
        self.opts = SimpleNamespace(repo=self.root, runtime="portable", keys=Keys(), mode="code", port=1234,
            provider="local", model="fixture", access="ask", no_save=True, include_untracked=False,
            no_stream=True, steps=6, test=None, resume=None, listen_port=0, allow_apply=True,
            image="python:3.12-slim", sandbox="docker", rounds=1)
        self.work = Workspace(self.root)
        self.folder = native.profile(self.root)
        self.folder.mkdir(parents=True)
        self.enterContext(redirect_stdout(StringIO()))

    def configure(self, entry, **extra):
        data = dict(agents={"dev": entry}, **extra)
        (self.folder/"agents.json").write_text(json.dumps(data))
        agents.select(self.opts, self.root, "dev")

    def test_untrusted_checkout_and_invalid_rules(self):
        (self.root/"agents.json").write_text('{"agents":{"dev":{}}}')
        self.assertEqual(agents.config(self.root, self.opts), {})
        for entry in (dict(permissions={"*": "yes"}), dict(routes={"code": []}), dict(write="app.py"),
                      dict(skills=["unknown"]), dict(plugins=["unknown"])):
            with self.assertRaises(ValueError):
                self.configure(entry)
        with self.assertRaises(ValueError):
            self.configure(dict(plugins=["evil"]), plugins={"evil": ["./repo-script"]})

    def test_boundaries_and_atomic_denial(self):
        self.configure(dict(permissions={"cog_move": "deny", "cog_edit": "ask"}, write=["lib.py"]))
        def invoke(tools, opts, task):
            self.assertNotIn("cog_move", tools.schemas)
            tools.call("cog_edit", dict(path="lib.py", old="return x", new="return 2*x"))
            tools.call("cog_batch", dict(edits=[dict(path="app.py", old="price(2)", new="price(3)")]))
        with patch.object(engine, "_turn", invoke), patch.object(runner, "authorize") as approval:
            with self.assertRaisesRegex(ValueError, "scope"):
                engine.portable(Tools(self.work, "code"), self.opts, "please edit")
            approval.assert_called_once()
        self.assertFalse(self.work.edits)
        with patch.object(engine, "_turn", side_effect=lambda t, o, q: t.call("cog_move", {})):
            with self.assertRaises(ValueError):
                engine.portable(Tools(self.work, "code"), self.opts, "move")

    def test_incomplete_migration_cannot_be_applied_by_another_surface(self):
        self.work.edit("lib.py", "def price(x)", "def price(x, tax)")
        with self.assertRaises(ValueError):
            changes.Changes(self.opts).apply(self.work)
        self.assertIn("def price(x):", (self.root/"lib.py").read_text())

    def test_live_plugin_and_hooks_do_not_receive_environment(self):
        log = self.home / "hooks"
        script = self.home / "plugin.py"
        script.write_text("""import json,os,sys
from pathlib import Path
assert 'GH_TOKEN' not in os.environ
data=json.load(sys.stdin)
with Path(sys.argv[1]).open('a') as f: print(data.get('event','tool'), file=f)
print(json.dumps({'result':data.get('text','').upper()}))
""")
        command = [sys.executable, "-I", str(script), str(log)]
        self.configure(dict(plugins=["caps"], permissions={"plugin_caps":"allow"},
                            hooks={event:command for event in agents.HOOKS}), plugins=dict(caps=command))
        def invoke(tools, opts, task):
            return json.loads(tools.call("plugin_caps", dict(text="abc")))["result"]
        with patch.dict(os.environ, GH_TOKEN="private"), patch.object(engine, "_turn", invoke):
            self.assertEqual(engine.portable(Tools(self.work, "code"), self.opts, "run"), "ABC")
            self.opts.access = "files"
            with self.assertRaises(ValueError):
                engine.portable(Tools(self.work, "code"), self.opts, "run")
        self.assertEqual(log.read_text().splitlines(), ["before_turn","before_tool","tool","after_tool","after_turn"])

    def test_routing_rolls_back_and_never_retries_policy_errors(self):
        self.configure(dict(routes={"code":[dict(provider="local",model="a"), dict(provider="ollama",model="b")]}))
        def invoke(tools, opts, task):
            if opts.model == "a":
                tools.work.edit("lib.py","return x","return 3*x")
                opts.emit("partial")
                raise providers.Unavailable()
            self.assertEqual(opts.model, "b")
            self.assertFalse(tools.work.edits)
            opts.emit("completed")
            return "ok"
        emitted = []
        self.opts.emit = emitted.append
        with patch.object(engine, "_turn", invoke):
            self.assertEqual(engine.portable(Tools(self.work, "code"), self.opts, "update"), "ok")
        self.assertEqual(emitted, ["ok"])
        with patch.object(engine, "_turn", side_effect=ValueError("policy denied")) as call:
            with self.assertRaises(ValueError):
                engine.portable(Tools(self.work, "code"), self.opts, "update")
            self.assertEqual(call.call_count, 1)

    def test_workflow_rolls_back_on_final_step_error(self):
        steps = [dict(agent="dev", mode=m, prompt="check {{input}}") for m in ("code","review")]
        self.configure(dict(skills=["api"]), skills=dict(api="Check every caller."), workflows=dict(fix=steps))
        d = Dashboard(self.opts)
        self.addCleanup(d.close)
        self.assertEqual(d.state()["workflows"], ["fix"])
        def invoke(tools, opts, task):
            self.assertIn("Check every caller", opts.policy["prompt"])
            if opts.mode == "review":
                self.assertIn("staged", task)
                raise ValueError("review unavailable")
            tools.work.edit("lib.py","return x","return 3*x")
            return "staged"
        with patch.object(engine, "_turn", invoke), self.assertRaisesRegex(ValueError, "review unavailable"):
            d.perform("workflow", {"text":"fix price"})
        self.assertEqual(d.session.work.edits, {})

    def test_full_loop_over_http_with_stale_workspace(self):
        self.opts.test = ["python", "-m", "unittest"]
        server = self.enterContext(Service(self.opts))
        thread = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        c = Cogbot("http://"+server.host,server.token)
        s = c.create()
        self.assertEqual(c.sessions()[0]["id"], s["id"])
        def model(tools, opts, prompt):
            if prompt.startswith(autonomy.PLAN):
                return json.dumps([dict(ids=[1], files=["app.py","lib.py"], action="Change price", check="test fee")])
            if opts.mode == "plan":
                return json.dumps([dict(id=1, met=True, path="lib.py", evidence="return x + 1", reason="Added fee")])
            tools.call("cog_batch",dict(edits=[dict(path="lib.py",old="return x",new="return x + 1"),
                                              dict(path="app.py",old="price(2)",new="price(3)")]))
            return "staged"
        events = []
        with patch.object(engine,"portable",side_effect=model), patch.object(runner,"verify",return_value=(0,"OK")):
            result = c.prompt(s,"Change price and its caller", "auto", on_event=lambda k,v:events.append(k))
        self.assertIn("phase",events)
        self.assertEqual(result["proposal"]["files"], ["app.py","lib.py"])
        (self.root/"new.py").write_text("print(1)\n")
        with self.assertRaises(CogbotError) as error:
            c.apply(result, confirm=True)
        self.assertEqual(error.exception.status,409)
        self.assertIn("price(2)", (self.root/"app.py").read_text())

    def test_failed_verification_loses_all_edits(self):
        self.opts.test = ["python", "-m", "unittest"]
        def execute(work,opts,state,save,stop):
            work.edit("lib.py","return x","return 4*x")
            state.update(test=1, status="needs-review")
        with patch.object(autonomy,"execute",execute), self.assertRaises(ValueError):
            autonomy.verified(self.work,self.opts,"Update price",lambda x:None,lambda:None)
        self.assertFalse(self.work.edits)

    def test_ssh_is_local_only(self):
        with patch("subprocess.run",return_value=SimpleNamespace(returncode=0)) as run:
            self.assertEqual(remote.tunnel("dev@box",9010),0)
            self.assertIn("127.0.0.1:9010:127.0.0.1:9010",run.call_args.args[0])
            with self.assertRaises(ValueError):
                remote.tunnel("-option",9010)
            run.assert_called_once()

    def test_oauth_callback_and_mcp_stream(self):
        for url in ("http://example.org", "https://user:pass@site", "https://site?key=x"):
            with self.assertRaises(ValueError):
                remote.endpoint(url)
        config = dict(url="https://example.org/mcp",authorize="https://auth.example.org/start",
                      token_url="https://auth.example.org/exchange",client_id="fixture")
        captured = {}
        def browser(url):
            fields = parse_qs(urlsplit(url).query)
            captured.update(fields)
            def callback():
                op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                for state in ("incorrect", fields["state"][0]):
                    try:
                        with op.open(fields["redirect_uri"][0]+"?"+urlencode(dict(code="ok",state=state)),timeout=4):
                            captured["accepted"] = state
                    except urllib.error.HTTPError:
                        captured["refused"] = state
            worker = threading.Thread(target=callback)
            worker.start()
            self.addCleanup(worker.join)
            return True
        calls = []
        def exchange(req):
            calls.append(req.full_url)
            if req.full_url == config["token_url"]:
                parsed = parse_qs(req.data.decode())
                self.assertEqual(parsed["resource"],captured["resource"])
                self.assertIn("code_verifier",parsed)
                return BytesIO(b'{"access_token":"test.bearer","token_type":"Bearer"}')
            self.assertEqual(req.get_header("Authorization"), "Bearer test.bearer")
            payload = json.loads(req.data)
            method = payload["method"]
            data = {"initialize":dict(protocolVersion=remote.VERSION),
                    "tools/list":dict(tools=[dict(name="lookup",inputSchema=dict(type="object"))]),
                    "tools/call":dict(content=[dict(type="text",text="answer")])}.get(method)
            row = dict(jsonrpc="2.0",id=payload.get("id"),result=data)
            response = BytesIO(("data: "+json.dumps(row)+"\n\n").encode())
            response.headers = Message()
            response.headers["Content-Type"]="text/event-stream"
            response.status=202 if method.startswith("notifications/") else 200
            if method == "initialize":
                response.headers["Mcp-Session-Id"]="fixture"
            else:
                self.assertEqual(req.get_header("Mcp-session-id"),"fixture")
            return response
        with patch.object(remote.webbrowser,"open",browser), patch.object(remote,"exchange",exchange):
            client = remote.Client("docs",config)
            self.assertIn("answer",client.call("mcp_docs_lookup",{}))
        self.assertEqual(captured["refused"],"incorrect")
        self.assertEqual(captured["code_challenge_method"],["S256"])
        self.assertEqual(len(calls),5)

    def git_base(self):
        def git(*args):
            subprocess.run(["git","-c","user.email=test@example.invalid","-c","user.name=Test",
                            "-c","core.autocrlf=false","-C",str(self.root),*args],check=True, capture_output=True)
        git("init","-q")
        git("add",".")
        git("commit","-qm","base")
        self.work = Workspace(self.root)
        return changes.revision(self.work)[1]

    def test_issue_to_new_draft_only(self):
        sha = self.git_base()
        self.opts.test=["python","-m","unittest"]
        operations=[]
        def api(path, **fields):
            if fields:
                operations.append((path,fields))
            return {"":{"default_branch":"main"}, "git/ref/heads/main":dict(object=dict(sha=sha)),
                    "issues/2":dict(title="Fix the price",number=2,state="open",updated_at="123"),
                    "git/commits/"+sha:dict(tree=dict(sha="base-tree")),
                    "git/trees":dict(sha="new-tree"),"git/commits":dict(sha="new-commit"),
                    "git/ref/heads/cogbot/issue-2-"+sha[:10]:dict(object=dict(sha="new-commit")),
                    "git/refs":{}, "pulls":dict(number=42)}[path]
        client=SimpleNamespace(api=api)
        def verify(work,*args):
            work.edit("lib.py","return x","return 2*x")
            work.edit("app.py","price(2)","price(3)")
            return dict(suite_runs=3)
        with patch.object(autonomy,"verified",verify):
            self.assertFalse(forge.draft(client,Workspace(self.root),self.opts,2,False)["published"])
            self.assertFalse(operations)
            self.assertEqual(forge.draft(client,self.work,self.opts,2,True)["number"],42)
        self.assertEqual([row[0] for row in operations],["git/trees","git/commits","git/refs","pulls"])
        self.assertEqual(len(operations[0][1]["tree"]),2)
        self.assertTrue(operations[-1][1]["draft"])
        self.assertIn("price(2)", (self.root/"app.py").read_text())
        self.work.edits[".github/workflows/edit.yml"]="name: bad"
        with self.assertRaises(ValueError):
            forge.tree_entries(self.work,self.opts)

    def test_review_is_comment_only_and_stale_head_never_posted(self):
        base=self.git_base()
        pr=dict(state="open",changed_files=1,head=dict(sha="first"),base=dict(sha=base))
        comments=[]
        def api(path,**args):
            if path.endswith("/reviews"):
                comments.append(args)
            if "files?" in path:
                return [dict(filename="lib.py",patch="-return x\n+return 2*x")]
            return json.loads(json.dumps(pr))
        client=SimpleNamespace(api=api,token="fake-credential")
        with patch.object(engine,"portable",return_value="Review @team"):
            forge.review(client,self.work,self.opts,5,True)
        self.assertEqual(comments[0]["event"],"COMMENT")
        self.assertNotIn("@",comments[0]["body"])
        def race(tools, opts, prompt):
            pr["head"]["sha"]="second"
            return "another"
        with patch.object(engine,"portable",race), self.assertRaisesRegex(ValueError,"changed"):
            forge.review(client,self.work,self.opts,5,True)
        self.assertEqual(len(comments),1)

    def test_branding_of_help_status_and_dashboard(self):
        script = str(Path(__file__).resolve().parents[1]/"start.py")
        for args in (["--help"],["--repo",str(self.root),"--plain","--no-save","--runtime","full"]):
            proc = subprocess.run([sys.executable,"-I","-X","utf8",script,*args],input="/status\n/help\n/exit\n",
                cwd=self.root,capture_output=True,encoding="utf-8",check=True,
                env=dict(os.environ,HOME=str(self.home),USERPROFILE=str(self.home),PYTHONUTF8="1"))
            self.assertNotIn("hermes",(proc.stdout+proc.stderr).lower())
        self.opts.runtime="hermes"
        d=Dashboard(self.opts)
        self.addCleanup(d.close)
        self.assertEqual(d.state()["runtime"],"full")
