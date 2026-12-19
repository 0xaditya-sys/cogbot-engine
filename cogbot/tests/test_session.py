"""Exercise interactive, installed and provider paths without credentials or external services."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

from cogbot import engine, settings, providers
from cogbot.credentials import Keys, hidden_key
from cogbot.shell import Session
from cogbot.workspace import Workspace

ROOT = Path(__file__).resolve().parents[2]


class Chat(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name).resolve()
        self.project = self.home / "My Project"
        self.project.mkdir()
        (self.project / "main.py").write_bytes(b"print(2)\n")
        self.opts = SimpleNamespace(keys=Keys(), repo=self.project, include_untracked=False,
                                    provider="local", model="test", steps=3, mode="code",
                                    port=1234, runtime="portable", test=None)
        self.chat = Session(self.opts)
        self.chat.refresh()
        self.out = io.StringIO()
        self.enterContext(redirect_stdout(self.out))
        self.enterContext(patch.object(settings, "preferences", return_value=self.home / "preferences.json"))
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}))
        for name in ("COGBOT_MODEL", "COGBOT_PROVIDER", "COGBOT_RUNTIME", "OPENAI_API_KEY"):
            os.environ.pop(name, None)

    def test_free_folder_and_nested_repo(self):
        (self.project / ".private").write_text("ignored")
        self.assertEqual(list(Workspace(self.project).base), ["main.py"])
        sub = self.project / "subfolder"
        sub.mkdir()
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        subprocess.run(["git", "-C", str(self.project), "add", "main.py"], check=True)
        self.assertEqual(Workspace(sub).root, self.project)
        self.assertNotIn(".private", Workspace(sub).base)
        self.assertIn(".private", Workspace(sub, True).base)

    def test_settings_hide_keys(self):
        example = "fixture-value-for-tests"
        with patch("cogbot.settings.hidden_key", return_value=example), \
             patch("cogbot.credentials._vault", return_value=None), \
             patch("builtins.input", side_effect=["openai", "n", "a-model"] if sys.platform == "win32"
                   else ["openai", "a-model"]):
            self.chat.handle("/settings")
        self.assertNotIn(example, self.out.getvalue())
        self.assertNotIn(example, settings.preferences().read_text())
        self.assertEqual(settings.load(), ("openai", "a-model", None))
        self.assertEqual(self.opts.keys.get("openai", "OPENAI_API_KEY"), (example, "session"))
        with self.assertRaises(ValueError):
            self.chat.handle("/model " + example)
        with patch("builtins.input", return_value="yes"), patch("cogbot.credentials._vault"):
            self.chat.handle("/forget")
        self.assertEqual(self.opts.keys.session, {})

    def test_no_visible_input_fallback(self):
        with patch.object(sys.stdin, "isatty", return_value=False), self.assertRaises(ValueError):
            hidden_key("deepseek")

    def test_no_secret_in_provider_error(self):
        with patch("urllib.request.OpenerDirector.open", side_effect=HTTPError(
                "https://example.invalid", 401, "never-show-this", {}, None)):
            with self.assertRaisesRegex(RuntimeError, "HTTP 401") as caught:
                providers.exchange("https://example.invalid", "never-show-this", "/models")
        self.assertNotIn("never-show-this", str(caught.exception))

    def test_headers_for_all_routes(self):
        for provider, (url, env) in providers.PROVIDERS.items():
            with self.subTest(provider=provider):
                if env:
                    self.opts.keys.set(provider, "test-" + provider)
                response = io.BytesIO(json.dumps({"data": [{"id": "sample"}]}).encode())
                with patch("urllib.request.OpenerDirector.open", return_value=response) as op:
                    ids = providers.model_ids(provider, None, self.opts.keys)
                req = op.call_args.args[0]
                self.assertEqual(ids, ["sample"])
                self.assertTrue(req.full_url.startswith(url + "/"))
                self.assertNotIn("test-", req.full_url)
                if provider == "anthropic":
                    self.assertEqual(req.get_header("X-api-key"), "test-anthropic")
                    self.assertIsNone(req.get_header("Authorization"))
                else:
                    self.assertEqual(req.get_header("Authorization"),
                                     "Bearer " + ("test-" + provider if env else "local-only"))

    def test_followups_and_switch(self):
        with patch.object(engine, "request", return_value={"role": "assistant", "content": "first reply"}) as req:
            self.chat.handle("Read the project")
            self.chat.handle("What should change?")
            sent = req.call_args.args[2]["messages"]
        self.assertEqual([m["role"] for m in sent], ["system", "user", "assistant", "user"])
        self.assertEqual(sent[2]["content"], "first reply")
        self.chat.handle("/model ollama new-id")
        self.assertEqual(self.opts.history, [])
        self.assertEqual(settings.load(), ("ollama", "new-id", None))

    def test_ping_isolated(self):
        self.opts.history = [{"role": "user", "content": "previous text"}]
        with patch.object(providers, "request", return_value={"content": "OK"}) as req:
            self.chat.handle("/ping")
        body = req.call_args.args[2]
        self.assertNotIn("previous text", str(body))
        self.assertNotIn("tools", body)
        self.assertNotIn("main.py", str(body))

    def test_claude_native_tool_and_approval(self):
        self.opts.provider, self.opts.port = "anthropic", None
        self.opts.keys.set("anthropic", "fixture-key")
        responses = [
            {"content": [{"type": "tool_use", "id": "a1", "name": "cog_edit",
                          "input": {"path": "main.py", "old": "2", "new": "3"}}]},
            {"content": [{"type": "text", "text": "Ready for review."}]},
        ]
        with patch.object(providers, "exchange", side_effect=responses) as exchange:
            self.chat.handle("Update example")
        request = exchange.call_args.args
        self.assertEqual(request[2], "/v1/messages")
        self.assertEqual(request[3]["messages"][-1]["content"][0]["tool_use_id"], "a1")
        self.assertIn("input_schema", request[3]["tools"][0])
        self.assertNotIn("fixture-key", str(request[3]))
        self.assertIn("2", (self.project / "main.py").read_text())
        with self.assertRaises(ValueError):
            self.chat.handle("/model openai some-model")
        with patch("builtins.input", return_value="apply"):
            self.chat.handle("/apply")
        self.assertIn("3", (self.project / "main.py").read_text())

    def test_rollback_a_failed_turn(self):
        self.chat.work.edit("main.py", "2", "3")
        def interrupt(tools, *_):
            tools.work.edit("main.py", "3", "4")
            raise KeyboardInterrupt
        with patch.object(engine, "portable", interrupt), self.assertRaises(KeyboardInterrupt):
            self.chat.handle("Make change")
        self.assertEqual(self.chat.work.edits["main.py"], "print(3)\n")
        self.chat.handle("/discard")
        self.assertFalse(self.chat.work.edits)

    def test_powershell_pipeline(self):
        with patch("builtins.input", side_effect=["\ufeff/model local sample-model", "/status", "/exit"]):
            self.assertEqual(self.chat.run(), 0)
        self.assertEqual(settings.load(), ("local", "sample-model", 1234))

    def test_model_picker(self):
        with patch.object(settings, "model_ids", return_value=["abc", "qwen-1", "qwen-2"]), \
             patch("builtins.input", return_value="2"):
            self.chat.handle("/models QWEN")
        self.assertEqual(self.opts.model, "qwen-2")

    def test_install_in_isolated_home(self):
        if os.name == "nt":
            self.skipTest("Windows installer exercised separately")
        script = ROOT / "cogbot" / "install.py"
        subprocess.run([sys.executable, "-I", str(script), "--lite"], cwd=self.home, check=True, capture_output=True)
        env = dict(os.environ, PATH=str(self.home / ".local/bin") + os.pathsep + os.environ["PATH"])
        (self.project / "cogbot.py").write_text('raise Exception("shadowed")')
        r = subprocess.run(["cogbot", "--lite"], cwd=self.project, capture_output=True, text=True, env=env,
                           input="/model local test-model\n/status\n/exit\n", check=True)
        self.assertIn(str(self.project), r.stdout)
        self.assertIn("local / test-model", r.stdout)
        self.assertTrue((self.home / ".cogbot" / "settings.json").exists())

    @unittest.skipUnless(sys.platform == "win32", "Windows Credential Manager")
    def test_windows_vault(self):
        from uuid import uuid4
        from cogbot.credentials import _vault
        provider = "fixture-" + str(uuid4())
        try:
            _vault(provider, "save", "fixture-value")
            self.assertEqual(_vault(provider, "read"), "fixture-value")
        finally:
            _vault(provider, "delete")
        self.assertIsNone(_vault(provider, "read"))
