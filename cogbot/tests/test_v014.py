"""Workbench API regression suite. All projects, models and commands are local fixtures."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from http.client import HTTPConnection
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cogbot import autonomy, desktop, engine, issues, jobs, sessions
from cogbot.credentials import Keys
from cogbot.dashboard_server import Server


class Workbench(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.repo = self.home / "fixture"
        self.repo.mkdir()
        self.a, self.b = self.repo/"a.py", self.repo/"b.py"
        self.a.write_bytes(b"A = 1\r\n")
        self.b.write_bytes(b"B = 1\n")
        (self.repo/".env").write_bytes(b"excluded")
        self.opts = SimpleNamespace(repo=self.repo, keys=Keys(), provider="local", model="fixture",
                                    mode="code", runtime="portable", test=None, steps=5, port=1234,
                                    include_untracked=False, no_save=False, resume=None, listen_port=0)
        self.server = self.enterContext(Server(self.opts))
        self.app = self.server.app
        self.addCleanup(self.app.close)

    def request(self, action, **data):
        return self.app.request(dict(action=action, rev=self.app.revision, **data))

    def edit(self, path, text):
        old = self.request("read", path=path)
        return self.request("edit", path=path, original=old["original"], text=text)

    def approved(self, allow, action, **data):
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(self.request, action, **data)
            try:
                for _ in range(250):
                    prompt = self.request("live")["prompt"]
                    if prompt or result.done():
                        break
                    time.sleep(.02)
                if result.done():
                    self.fail(f"Expected approval, got {result.result()}")
                self.assertIsNotNone(prompt)
                with self.assertRaises(ValueError):
                    self.request("approve", id="stale", allow=True)
                self.request("approve", id=prompt["id"], allow=allow)
                return result.result(timeout=15)
            finally:
                if not result.done():
                    self.app.close()

    def test_authentication_origin_and_assets(self):
        s = self.server
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.shutdown)
        def send(method, url, **overrides):
            headers = {"Origin":s.origin, "Host":s.host, "Content-Type":"application/json",
                       "Authorization":"Bearer "+s.key}
            c = HTTPConnection(s.host, timeout=5)
            c.request(method, url, '{"action":"state"}', headers|overrides)
            reply = c.getresponse()
            body = reply.read()
            c.close()
            return reply.status, body, reply.headers
        for url in ("/", "/mark.svg", "/app.js", "/style.css"):
            code, body, headers = send("GET", url)
            self.assertEqual(code, 200)
            self.assertNotIn(s.key.encode(), body)
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(send("GET", "/../a.py")[0], 404)
        for headers in ({"Origin":"https://example.org"}, {"Host":"example.org"},
                        {"Authorization":"wrong"}, {"Content-Type":"text/plain"}):
            self.assertEqual(send("POST", "/api", **headers)[0], 403)
        self.assertEqual(json.loads(send("POST","/api")[1])["files"], ["a.py","b.py"])

    def test_multi_file_apply_undo_and_conflicts(self):
        self.edit("a.py","A = 2\n")
        result = self.edit("b.py","B = 2\n")["state"]
        self.assertEqual([f["path"] for f in result["diff"]], ["a.py","b.py"])
        with self.assertRaises(ValueError):
            self.request("apply")
        self.b.write_bytes(b"external\n")
        with self.assertRaises(ValueError):
            self.request("apply",confirm="apply")
        self.assertEqual(self.a.read_bytes(), b"A = 1\r\n")
        self.b.write_bytes(b"B = 1\n")
        self.request("apply",confirm="apply")
        self.assertEqual(self.a.read_bytes(), b"A = 2\r\n")
        self.assertEqual(self.b.read_bytes(), b"B = 2\n")
        self.approved(True, "undo")
        self.assertEqual(self.a.read_bytes(), b"A = 1\r\n")
        self.assertEqual(self.b.read_bytes(), b"B = 1\n")

    def test_stale_editor_and_invalid_paths(self):
        for path in (".env", "../out", ".git/config", "bad.pem"):
            with self.assertRaises(ValueError):
                self.request("read",path=path)
            with self.assertRaises(ValueError):
                self.request("edit",path=path,text="invalid")
        old = self.request("read",path="a.py")
        self.edit("a.py","second")
        with self.assertRaisesRegex(ValueError,"stale"):
            self.request("edit",path="a.py",text="third",original=old["original"])
        with self.assertRaisesRegex(ValueError,"changed"):
            self.app.request(dict(action="apply",confirm="apply",rev=0))
        self.request("discard")
        self.assertFalse(self.app.session.work.edits)

    def test_terminal_approval_and_snapshot(self):
        self.app.session.work.sandbox = "host"
        self.edit("a.py","PROPOSED\n")
        cmd = "type a.py" if os.name=="nt" else "cat a.py"
        with self.assertRaisesRegex(ValueError,"declined"):
            self.approved(False,"terminal",text=cmd)
        res = self.approved(True,"terminal",text=cmd)["result"]
        self.assertEqual(res["code"],0)
        self.assertIn("PROPOSED",res["output"])
        self.assertNotIn("PROPOSED",self.a.read_text())

    def test_session_and_usage(self):
        def ask(tools, opts, text):
            self.assertEqual(opts.access,"files")
            opts.emit("hello")
            self.assertEqual(self.request("live")["stream"],"hello")
            opts.usage.record(20, 2)
            return "hello"
        with patch.object(engine, "chat_step", return_value=({}, "hello", [])):
            result = self.request("ask", text="help", mode="plan")["state"]
        self.assertTrue(result["saved"])
        self.request("new")
        self.request("resume",id=result["session"])
        self.assertEqual(self.request("state")["messages"], result["messages"])
        with patch.object(engine, "portable", side_effect=ask):
            state = self.request("ask",text="review",mode="review")["state"]
        self.assertEqual(state["stats"][0]["input"],20)
        self.assertEqual(self.request("live")["stream"],"")

    def test_model_selection_and_private_chat(self):
        self.opts.no_save = True
        key = "test-only-session-value"
        with patch.dict(os.environ, OPENAI_API_KEY=""):
            res = self.request("model",provider="openai",text="test",key=key)
            self.assertNotIn(key,json.dumps(res))
        with patch.object(engine,"portable",return_value="ok"):
            state = self.request("ask",text="hi",mode="plan")["state"]
        self.assertFalse(state["saved"])
        self.assertEqual(len(state["messages"]),2)
        self.assertFalse(sessions.entries(self.app.session.work))
        with self.assertRaises(ValueError):
            self.request("start",text="edit")

    def test_github_preview_and_branch(self):
        with patch.object(issues, "fetch", return_value="Check A") as fetch, patch.object(
                engine,"portable",return_value="reviewed") as model:
            with self.assertRaisesRegex(ValueError,"declined"):
                self.approved(False,"issue",text="owner/repo#17")
            model.assert_not_called()
            self.approved(True,"issue",text="owner/repo#17")
            fetch.assert_called_with("owner/repo#17")
            self.assertTrue(model.called)
        def git(*args):
            subprocess.run(["git","-C",str(self.repo),*args], check=True, capture_output=True)
        git("init","-b","main")
        git("remote","add","origin","git@github.com:example/fixture.git")
        git("add",".")
        git("-c","user.name=Test","-c","user.email=test@example.org","commit","-m","initial")
        self.request("refresh")
        state = self.approved(True,"branch",text="feature")["state"]
        self.assertEqual(state["remote"],"https://github.com/example/fixture")
        self.assertEqual(state["branch"],"feature")
        self.assertIn("feature", self.request("git")["result"]["branches"])

    def test_parallel_checkpoints_and_collection(self):
        paths = ["a.py","b.py"]
        plan = [dict(ids=[i],files=[p],action="Update "+p,check="Check constant") for i,p in enumerate(paths,1)]
        def fake(tools, opts, prompt):
            if opts.mode=="plan":
                if prompt.startswith(autonomy.PLAN):
                    return json.dumps(plan)
                return json.dumps([dict(id=i,path=p,evidence="L1",met=True,reason="value")
                                   for i,p in enumerate(paths,1)])
            path, = tools.write_scope
            tools.call("cog_edit",dict(path=path,old="1",new="2"))
            return "done"
        with patch.object(jobs,"launch") as launch:
            self.approved(True,"start",text="Update a.py. Update b.py.",parallel=True)
            work, opts, target = launch.call_args.args
        self.assertEqual(self.request("live")["tasks"][0]["status"],"queued")
        updates = []
        save = jobs.save
        def record(path, data, opts):
            save(path,data,opts)
            updates.append(self.request("live")["tasks"][0])
        with patch.object(engine,"portable",side_effect=fake), patch.object(jobs,"save",side_effect=record):
            jobs.run(work,opts,target,jobs.load(target))
        self.assertTrue(any(len(t["workers"])==2 for t in updates))
        self.assertTrue(any(w["status"]=="awaiting merge" for t in updates for w in t["workers"]))
        self.assertFalse(updates[-1]["workers"])
        result = self.request("collect",id=target.stem)["state"]
        self.assertEqual(result["edits"], paths)
        self.assertEqual(self.a.read_bytes(),b"A = 1\r\n")

    def test_desktop_uses_private_pipe(self):
        with patch.object(desktop,"command",return_value=["Cogbot.exe"]), patch.object(
                desktop.subprocess,"Popen") as launch:
            desktop.window(self.server.url)
            self.assertEqual(launch.call_args.args[0], ["Cogbot.exe", "--attached-workspace"])
            proc = launch.return_value.__enter__.return_value
            proc.communicate.assert_called_once_with((self.server.url+"\n").encode("ascii"))

    def test_desktop_never_falls_back_to_system_browser(self):
        with patch.dict(os.environ, COGBOT_DESKTOP_PATH="relative/path"), patch.object(
                desktop.subprocess,"Popen") as launch:
            with self.assertRaises(ValueError):
                desktop.window(self.server.url)
            launch.assert_not_called()
