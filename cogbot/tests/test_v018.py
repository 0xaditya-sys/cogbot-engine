"""Exercise the public CLI and SDK against a real loopback Chat Completions fixture."""
from concurrent.futures import ThreadPoolExecutor
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

from cogbot.sdk import Cogbot, CogbotError

ROOT = Path(__file__).resolve().parents[1]


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"data":[{"id":"fixture"}]}')

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append(body)
        last = body["messages"][-1]
        text = last["content"]
        if "wait-here" in text:
            self.server.entered.set()
            self.server.release.wait(10)
        delta, finish = dict(content="Completed \u2713"), "stop"
        if "sensitive-output" in text:
            delta = dict(content="sk-" + "x"*32)
        if last["role"] == "user" and "rename" in text:
            edits = [dict(path="lib.py", old="def old()", new="def new()")]
            if "incomplete" not in text:
                edits += [dict(path="app.py", old="from lib import old\nold()", new="from lib import new\nnew()")]
            fn = dict(name="cog_batch", arguments=json.dumps(dict(edits=edits)))
            delta = dict(tool_calls=[dict(index=0, id="batch", type="function", function=fn)])
            finish = "tool_calls"
        payload = {"choices": [dict(index=0, finish_reason=finish, delta=delta)]}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(("data: " + json.dumps(payload) + "\n\ndata: [DONE]\n\n").encode())


class LocalAPI(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo = home / "Example project"
        self.repo.mkdir()
        self.lib, self.app = self.repo/"lib.py", self.repo/"app.py"
        self.lib.write_bytes(b"def old(): pass\n")
        self.app.write_bytes(b"from lib import old\nold()\n")
        self.env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), PYTHONUTF8="1")
        self.model = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Model))
        self.model.calls = []
        self.model.entered, self.model.release = threading.Event(), threading.Event()
        threading.Thread(target=self.model.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(self.model.shutdown)
        self.addCleanup(self.model.release.set)

    def start(self, *options):
        cmd = [sys.executable, "-I", str(ROOT/"start.py"), "serve", "--lite", "--repo", str(self.repo),
               "--provider", "local", "--model", "fixture", "--port", str(self.model.server_port), *options]
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, env=self.env, cwd=self.repo)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait, timeout=8)
        if "--background" not in options:
            self.addCleanup(lambda: process.terminate() if process.poll() is None else None)
        self.info = json.loads(process.stdout.readline())
        self.port = int(self.info["url"].split(":")[-1])
        client = Cogbot(self.info["url"], self.info["token"], timeout=12)
        self.addCleanup(client.shutdown)
        if "--background" in options:
            self.assertEqual(process.wait(timeout=5), 0)
            self.assertNotEqual(self.info["pid"], process.pid)
        return client

    def rejected(self, status, fn, *args, **kwargs):
        with self.assertRaises(CogbotError) as error:
            fn(*args, **kwargs)
        self.assertEqual(error.exception.status, status)

    def test_authenticated_background(self):
        client = self.start("--background")
        self.assertFalse(client.status()["allowApply"])
        self.assertEqual(client.models(), ["fixture"])
        self.rejected(401, Cogbot(self.info["url"], "invalid").status)
        with self.assertRaises(ValueError):
            Cogbot("http://example.org:80", self.info["token"])
        for header, value in [("Host", "untrusted.invalid"), ("Origin", "null")]:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            with self.subTest(header=header):
                conn.request("GET", "/v1/status", headers={header: value, "Authorization": "Bearer "+self.info["token"]})
                self.assertEqual(conn.getresponse().status, 403)
            conn.close()
        result = client.prompt(client.create(), "rename old", "code")
        self.rejected(403, client.apply, result, confirm=True)
        self.assertIn("old", self.lib.read_text())
        moved = self.repo.rename(self.repo.with_name("Moved project"))
        self.rejected(409, client.prompt, result, "pending")
        client.discard(result)
        self.rejected(502, client.prompt, client.get(result), "missing project")
        moved.rename(self.repo)

    def test_batch_approval_and_replay(self):
        c = self.start("--allow-apply")
        events = []
        session = c.create()
        result = c.prompt(session, "rename old", "code", on_event=lambda *event: events.append(event))
        self.assertEqual([e[0] for e in events], ["start", "tool", "tool", "progress"])
        self.assertEqual(events[2][1]["status"], "completed")
        proposal = result["proposal"]
        self.assertEqual(proposal["files"], ["app.py", "lib.py"])
        self.assertEqual(proposal["findings"], [])
        self.assertIn("+def new()", proposal["diff"])
        self.assertEqual(c.get(session)["proposal"], proposal)
        self.assertIn("old", self.app.read_text())
        self.rejected(409, c.prompt, result, "replace pending", "code")
        self.rejected(409, c.apply, session, confirm=True)
        self.rejected(403, c.apply, result, confirm=1)
        applied = c.apply(result, confirm=True)
        self.assertIsNone(applied["proposal"])
        self.assertEqual(self.app.read_bytes(), b"from lib import new\nnew()\n")
        self.assertEqual(self.lib.read_bytes(), b"def new(): pass\n")
        self.rejected(409, c.apply, result, confirm=True)
        c.close(applied)
        self.rejected(404, c.get, applied)

    def test_stale_second_file_and_unedited_test_block_entire_batch(self):
        c = self.start("--allow-apply")
        result = c.prompt(c.create(), "rename old", "code")
        original = self.lib.read_bytes()
        self.lib.write_bytes(b"# external edit\n")
        self.rejected(409, c.apply, result, confirm=True)
        self.assertIn("old", self.app.read_text())
        self.assertIn("external", self.lib.read_text())
        self.lib.write_bytes(original)
        (self.repo/"test_lib.py").write_bytes(b"import lib\n")
        self.rejected(409, c.apply, result, confirm=True)
        self.assertEqual(self.lib.read_bytes(), original)
        self.assertIsNone(c.discard(result)["proposal"])

    def test_incomplete_rename(self):
        c = self.start("--allow-apply")
        result = c.prompt(c.create(), "rename incomplete", "code")
        self.assertTrue(result["proposal"]["findings"])
        self.rejected(409, c.apply, result, confirm=True)
        self.assertIn("old", self.lib.read_text())

    def test_read_only_history_and_sensitive_content(self):
        c = self.start()
        s = c.prompt(c.create(), "first question")
        self.assertIsNone(s["proposal"])
        tools = [t["function"]["name"] for t in self.model.calls[0]["tools"]]
        self.assertFalse({"cog_edit", "cog_batch", "cog_test", "cog_move", "cog_patch"}.intersection(tools))
        c.prompt(s, "next question", "review")
        self.assertIn("first question", str(self.model.calls[-1]["messages"]))
        other = c.create()
        self.rejected(400, c.prompt, other, self.info["token"])
        events = []
        self.rejected(422, c.prompt, other, "sensitive-output", on_event=lambda *e: events.append(e))
        self.assertNotIn("sk-", str(events))
        self.assertEqual(c.get(other), other)
        self.assertNotIn("first question", str(self.model.calls[-1]["messages"]))

    def test_cancel_and_single_writer(self):
        c = self.start()
        s = c.create()
        with ThreadPoolExecutor(1) as pool:
            turn = pool.submit(c.prompt, s, "wait-here", on_event=lambda *e: None)
            try:
                self.assertTrue(self.model.entered.wait(5))
                self.assertEqual(c.status()["active"], s["id"])
                self.rejected(409, c.create)
                self.rejected(409, c.cancel, dict(s, revision=1))
                c.cancel(s)
            finally:
                self.model.release.set()
            self.rejected(409, turn.result, timeout=5)
        self.assertEqual(c.get(s), s)
        self.assertIsNone(c.status()["active"])

    def test_reject_workspace_override_and_bad_body(self):
        c = self.start()
        self.rejected(400, c._request, "POST", "/sessions", {"repo": ".."})
        self.rejected(400, c._request, "POST", "/sessions", [])
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("POST", "/v1/sessions", headers={"Authorization": "Bearer " + self.info["token"],
                                                      "Content-Length": "512001"})
        self.assertEqual(conn.getresponse().status, 413)
        conn.close()
        self.assertIsNone(c.status()["active"])

    def test_session_limit_and_validation(self):
        c = self.start()
        sessions = [c.create() for _ in range(8)]
        self.rejected(409, c.create)
        self.rejected(409, c.close, dict(sessions[0], revision=False))
        c.close(sessions[0])
        self.rejected(400, c.prompt, c.create(), " ", "plan")
        self.rejected(400, c.prompt, sessions[1], "do it", "shell")
        self.assertEqual(self.model.calls, [])


if __name__ == "__main__":
    class TypeScript(LocalAPI):
        def test_node_client(self):
            self.start("--allow-apply", "--no-save")
            subprocess.run(["node", str(ROOT/"tests/sdk.mjs")], input=json.dumps(self.info).encode(),
                           cwd=self.repo, env=self.env, check=True, timeout=30)

    unittest.main(defaultTest="TypeScript.test_node_client")
