"""Network-free protocol, media, terminal and timeline regressions."""
import base64
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import threading
import time
import unittest
from unittest.mock import patch

from cogbot import acp, engine, media, sessions
from cogbot.credentials import Keys
from cogbot.dashboard_api import Dashboard
from cogbot.tools import Tools
from cogbot.terminal import Terminal


class Clients(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=home))
        self.repo = home / "app"
        self.repo.mkdir()
        (self.repo / "source.py").write_bytes(b"base = 1\n")
        self.opts = SimpleNamespace(repo=self.repo, model="test", provider="local", keys=Keys(),
                                    mode="code", steps=5, port=1234, include_untracked=False, no_save=False,
                                    resume=None, runtime="portable", test=None)
        self.dashboard = Dashboard(self.opts)
        self.addCleanup(self.dashboard.close)
        self.work = self.dashboard.session.work
        self.out = StringIO()
        self.agent = acp.Server(self.opts, self.out)

    def request(self, action, **params):
        return self.dashboard.request(dict(action=action, rev=self.dashboard.revision, **params))

    def rpc(self, method, rid=1, **params):
        self.agent.handle(dict(jsonrpc="2.0", method=method, id=rid, params=params))

    def messages(self):
        return [json.loads(line) for line in self.out.getvalue().splitlines()]

    def wait(self, predicate):
        for _ in range(300):
            if predicate():
                return
            time.sleep(.01)
        self.fail("Expected a protocol event")

    def new(self):
        self.rpc("initialize",protocolVersion=1)
        self.rpc("session/new",2,cwd=str(self.repo),mcpServers=[])
        return self.messages()[-1]["result"]["sessionId"]

    def test_cancellation_denies_pending_write_and_late_approval(self):
        sid = self.new()
        def edit(tools, opts, task):
            tools.work.edit("source.py","1","2")
            return "ready"
        with patch.object(engine, "portable", side_effect=edit):
            self.rpc("session/prompt",3,sessionId=sid,prompt=[dict(type="text",text="change")])
            self.wait(lambda: any(x.get("method")=="session/request_permission" for x in self.messages()))
            ticket = self.messages()[-1]["id"]
            self.rpc("session/cancel",None,sessionId=sid)
            self.agent.handle(dict(jsonrpc="2.0",id=ticket,result=dict(outcome=dict(outcome="selected",optionId="apply"))))
            self.wait(lambda: any(m.get("id")==3 for m in self.messages()))
        self.assertEqual(self.messages()[-1]["result"]["stopReason"],"cancelled")
        self.assertEqual((self.repo/"source.py").read_bytes(),b"base = 1\n")

    def test_prompt_rejects_unknown_session_and_untrusted_server(self):
        self.new()
        self.rpc("session/new",4,cwd=str(self.repo),mcpServers=[dict(command="ignored")])
        self.rpc("session/prompt",5,sessionId="unknown",prompt=[])
        self.rpc("other",6)
        self.assertEqual([m["error"]["code"] for m in self.messages()[-3:]],[-32602,-32602,-32601])

    def test_image_and_text_not_saved_or_replayed(self):
        png = base64.b64encode(b"\x89PNG\r\n\x1a\nbinary pixels").decode()
        payload = [dict(name="screen.png",type="image/png",data=png),
                   dict(name="notes.txt",type="text/plain",data=base64.b64encode(b"ephemeral text").decode())]
        with patch.object(engine, "chat_step",return_value=({}, "Reviewed.", [])) as step:
            state = self.request("ask", mode="plan", text="Read these", attachments=payload)["state"]
            blocks = step.call_args.args[4][-1]["content"]
            self.assertIn(png,blocks[1]["image_url"]["url"])
            self.assertIn("ephemeral text",blocks[2]["text"])
            self.assertEqual(self.opts.media,[])
            self.request("ask", mode="plan",text="Next question")
            history = json.dumps(step.call_args.args[4])
        checkpoint = json.dumps(sessions.load(self.work,state["session"]))
        for value in (png,"ephemeral text"):
            self.assertNotIn(value,checkpoint+history)
        claude = media.content("Describe",media.prepare(self.work,self.opts,payload),True)
        self.assertEqual(claude[1]["source"]["data"],png)

    def test_invalid_attachments(self):
        for name,mime,data in [(".env","text/plain",b"secret"),("../outside","text/plain",b"text"),
                 ("file.png","image/png",b"fake"),("data","text/plain",b"x"*96001),
                 ("secret.txt","text/plain",b'password="private string"'),("file","text/plain",b"binary\0")]:
            with self.subTest(name=name),self.assertRaises(ValueError):
                media.prepare(self.work,self.opts,[dict(name=name,type=mime,data=base64.b64encode(data).decode())])

    def test_provider_error_clears_media(self):
        with patch.object(engine, "portable",side_effect=ValueError("offline")):
            with self.assertRaisesRegex(ValueError,"offline"):
                self.request("ask",mode="code",text="task",attachments=[dict(type="text/plain",name="a",data="eA==")])
        self.assertFalse(self.opts.media)
        self.assertFalse(self.dashboard.session.messages)

    def test_live_tool_timeline_bounded_and_redacted(self):
        tools = Tools(self.work, "plan")
        tools.timeline = self.dashboard.session.timeline
        self.opts.keys.session["local"]="not-for-the-ui"
        tools.call("cog_read",dict(path="source.py",start=1))
        tools.call("cog_read",dict(path="not-for-the-ui",start=1))
        events = self.request("live")["timeline"]
        self.assertEqual([row["status"] for row in events],["completed","failed"])
        self.assertNotIn("not-for-the-ui",json.dumps(events))
        for _ in range(90):
            tools.timeline.start("more", {})
        self.assertEqual(len(tools.timeline.snapshot()),80)
        self.request("new")
        self.assertEqual(self.request("live")["timeline"],[])

    def test_terminal_offsets_and_raw_input(self):
        term = Terminal.__new__(Terminal)
        term.log, term.lock, term.position = "", threading.Lock(), 0
        term.name = "id"
        sent = []
        term.proc = SimpleNamespace(poll=lambda:None,stdin=SimpleNamespace(write=sent.append,flush=lambda:None))
        term.append("A\r😀")
        self.assertEqual(term.view()["position"],4)
        self.assertEqual(term.view()["raw"], "A\r😀")
        self.assertEqual(term.view()["output"], "A😀")
        term.send("\x1b[A",raw=True)
        term.send("echo ok")
        self.assertEqual(sent,[b"\x1b[A",b"echo ok\n"])
