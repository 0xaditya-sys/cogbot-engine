"""Offline tests. No model credentials, internet access or actual projects needed."""
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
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

from cogbot import engine
from cogbot.__main__ import main
from cogbot.workspace import Workspace, safe_display
from cogbot.tools import Tools


class Fixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.path = self.root / "calc.py"
        self.path.write_bytes(b"def add(a,b):\r\n    return a-b\r\n")
        (self.root / ".env").write_text("sensitive")
        (self.root / "config.txt").write_text('token = "' + "x" * 20 + '"')
        (self.root / "binary").write_bytes(b"a\0b")
        (self.root / ".github/workflows").mkdir(parents=True)
        (self.root / ".github/workflows/ci.yml").write_text("permissions: write-all\n- uses: actions/checkout@main\n")
        self.stage()
        (self.root / "notes").write_text("private")
        self.work = Workspace(self.root)
        self.tools = Tools(self.work, "code")

    def stage(self):
        subprocess.run(["git", "-C", str(self.root), "add", "-f", "."], check=True)

    def test_exclusions_and_hygiene(self):
        self.assertEqual(set(self.work.files()), {"calc.py", ".github/workflows/ci.yml"})
        self.assertEqual(len(self.work.alerts), 3)
        self.assertNotIn("x"*20, str(self.work.alerts))
        self.assertNotIn("sensitive", self.tools.call("cog_search", {"text": "sensitive"}))

    def test_cli_check(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["check", "--repo", str(self.root)]), 1)
        self.assertIn("config.txt:1", output.getvalue())
        self.assertNotIn("x"*20, output.getvalue())

    def test_readonly_enforced(self):
        for mode in ("review", "plan"):
            tools = Tools(self.work, mode)
            self.assertNotIn("cog_edit", tools.schemas)
            for name in ("cog_test", "cog_edit", "terminal", "write_file"):
                self.assertIn("error", json.loads(tools.call(name, {})))
        self.assertFalse(self.work.edits)

    def test_path_guard(self):
        for path in ("../oops", "/tmp/oops", ".git/config", "C:/oops", "a\\b",
                     ".env.local", "notes", "config.txt", "private.pem", "con.txt", "sub/LPT1", "x\nhi"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.work.edit(path, "", "bad")

    def test_links(self):
        try:
            (self.root / "link").symlink_to(self.path)
            os.link(self.path, self.root / "hardlink")
        except OSError:
            self.skipTest("Links unavailable")
        self.stage()
        self.assertNotIn("calc.py", Workspace(self.root).base)
        self.assertNotIn("link", Workspace(self.root).base)
        with self.assertRaises(ValueError):
            self.work.edit("link", "", "bad")

    def test_conflicting_proposals(self):
        self.work.edit("added/test.py", "", "print(1)")
        for key in ("added", "added/test.py/source", "calc.py/nested", "ADDED/test.py"):
            with self.assertRaises(ValueError):
                self.work.edit(key, "", "hello")

    def test_stale_edits_abort_batch(self):
        self.work.edit("new/file", "", "test")
        self.work.edit("calc.py", "a-b", "a+b")
        self.path.write_text("user edit")
        with self.assertRaises(ValueError):
            self.work.apply()
        self.assertFalse((self.root / "new/file").exists())
        self.assertEqual(self.path.read_text(), "user edit")

    def test_diff_and_apply(self):
        self.work.edit("calc.py", "a-b", "a+b")
        self.work.edit("tests/new.py", "", "assert True\n")
        self.assertIn("a-b", self.path.read_text())
        self.assertIn("+    return a+b", "".join(self.work.diff()))
        self.assertIn("a+b", self.tools.call("cog_read", {"path": "calc.py", "start": 1}))
        self.work.apply()
        self.assertIn(b"a+b\r\n", self.path.read_bytes())
        self.assertEqual((self.root / "tests/new.py").read_text(), "assert True\n")

    def test_ambiguous_or_missing(self):
        for old in ("a", "", "missing"):
            with self.assertRaises(ValueError):
                self.work.edit("calc.py", old, "x")

    def test_arguments(self):
        for args in ({}, {"offset": -1, "contains": ""}, {"contains": "", "offset": True}):
            self.assertIn("error", json.loads(self.tools.call("cog_files", args)))

    def test_terminal_control_characters(self):
        self.assertNotIn("\x1b", safe_display("\x1b[2J"))

    def test_routes(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "example"}, clear=True), patch("cogbot.credentials._vault", return_value=None):
            self.assertEqual(engine.route("openai")[1], "example")
            self.assertEqual(engine.route("ollama")[1], "local-only")
            with self.assertRaises(ValueError):
                engine.route("gemini")
            with self.assertRaises(ValueError):
                engine.route("openai", 5000)

    def test_preapproved_command(self):
        self.work.sandbox = "host"
        command = [sys.executable, "-c", "import os,calc; assert calc.add(2,3)==5; assert 'OPENAI_API_KEY' not in os.environ"]
        self.work.edit("calc.py", "a-b", "a+b")
        tools = Tools(self.work, "code", command)
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            self.enterContext(patch.object(stream, "isatty", return_value=True))
        with patch.dict(os.environ, {"OPENAI_API_KEY": "example"}):
            with patch("builtins.input", return_value="no"):
                self.assertIn("declined", tools.call("cog_test", {}))
            with patch("builtins.input", return_value="run"):
                self.assertIn("exit 0", tools.call("cog_test", {}))
        self.assertIn("a-b", self.path.read_text())

    def test_provider_loop(self):
        requests = []

        class Model(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, body))
                reply = {"role": "assistant", "content": "Prepared fix"}
                calls = [("cog_read", {"path": "calc.py", "start": 1}),
                         ("cog_edit", {"path": "calc.py", "old": "a-b", "new": "a+b"})]
                if len(requests) <= len(calls):
                    name, args = calls[len(requests)-1]
                    reply.update(content=None, tool_calls=[{
                        "id": str(len(requests)), "type": "function",
                        "function": {"name": name, "arguments": json.dumps(args)}}])
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [{"message": reply}]}).encode())

        with HTTPServer(("127.0.0.1", 0), Model) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                output = io.StringIO()
                with redirect_stdout(output), patch.object(sys.stdin, "isatty", return_value=False):
                    rc = main(["code", "Fix add", "--repo", str(self.root), "--provider", "local",
                               "--model", "fixture", "--port", str(server.server_port), "--runtime", "portable"])
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(rc, 0)
        self.assertEqual(len(requests), 3)
        self.assertEqual(requests[0][0], "/v1/chat/completions")
        self.assertIn("a-b", requests[1][1]["messages"][-1]["content"])
        self.assertIn("+    return a+b", output.getvalue())
        self.assertIn("Discarded", output.getvalue())
        self.assertIn("a-b", self.path.read_text())

    def test_limit(self):
        opts = SimpleNamespace(provider="local", model="demo", port=None, steps=1, mode="code")
        with patch.object(engine, "request", return_value={"role": "assistant", "tool_calls": [
                {"function": {"name": "cog_checks", "arguments": "{}"}, "id": "a"}]}):
            with self.assertRaisesRegex(RuntimeError, "Step limit"):
                engine.portable(self.tools, opts, "check")

    @unittest.skipUnless(os.environ.get("COGBOT_TEST_HERMES") == "1", "requires Hermes environment")
    def test_hermes_tool_dispatch(self):
        from tools.registry import registry
        from tools.toolsets import resolve_toolset
        engine.register(self.tools)
        self.assertEqual(set(resolve_toolset("cogbot")), set(self.tools.schemas))
        result = registry.dispatch("cog_read", {"path": "calc.py", "start": 1})
        self.assertIn("a-b", json.loads(result)["result"])
        registry.dispatch("cog_edit", {"path": "calc.py", "old": "a-b", "new": "a+b"})
        self.assertIn("a+b", self.work.edits["calc.py"])
        self.assertIn("a-b", self.path.read_text())

        engine.register(Tools(self.work, "plan"))
        self.assertNotIn("cog_edit", resolve_toolset("cogbot"))
        self.assertIsNone(registry.get_entry("cog_edit"))
