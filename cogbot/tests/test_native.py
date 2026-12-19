"""Capabilities and trust boundaries independent of live API credentials."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from cogbot import native
from cogbot.credentials import Keys
from cogbot.workspace import Workspace


class Native(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / "project"
        root.mkdir()
        (root / "example.txt").write_text("original")
        self.work = Workspace(root)
        self.opts = SimpleNamespace(keys=Keys(), mode="code", provider="local", port=1234,
                                    steps=18, model="sample", history=[])
        self.enterContext(patch.dict(os.environ))
        self.enterContext(patch("pathlib.Path.home", return_value=Path(temp.name)))

    def test_profile_bound_to_project(self):
        p = native.activate(self.work)
        self.assertTrue(p.is_dir())
        self.assertEqual(p, native.profile(self.work.root / ".." / "project"))
        self.assertNotEqual(p, native.profile(self.work.root.parent / "another"))
        self.assertFalse(p.is_relative_to(self.work.root))
        self.assertEqual(str(p), os.environ["HERMES_HOME"])

    def test_retain_compressed_tool_transcript(self):
        history = [{"role": "user", "content": str(i)} for i in range(30)]
        self.opts.history = history
        compacted = [{"role": "user", "content": "summary"}, {"role": "assistant", "content": "ok"}]
        agent = Mock(valid_tool_names=native.READ_TOOLS, compression_enabled=True)
        agent.run_conversation.return_value = {"messages": compacted, "completed": True, "final_response": "ok"}
        cls = Mock(return_value=agent)
        self.assertEqual(native.run_agent(cls, self.opts, self.work, "request", "prompt", native.READ_TOOLS), "ok")
        self.assertEqual(agent.run_conversation.call_args.kwargs["conversation_history"], history)
        self.assertEqual(self.opts.history, compacted)
        self.assertFalse(cls.call_args.kwargs["skip_memory"])
        self.assertFalse(cls.call_args.kwargs["skip_context_files"])

    def test_unexpected_tool_stops_before_inference(self):
        agent = Mock(valid_tool_names=native.READ_TOOLS | {"terminal"}, compression_enabled=True)
        with self.assertRaisesRegex(RuntimeError, "Unexpected"):
            native.run_agent(Mock(return_value=agent), self.opts, self.work, "go", "", native.READ_TOOLS)
        agent.run_conversation.assert_not_called()

    def test_tasks_are_independent_and_read_only(self):
        agent = Mock(valid_tool_names=native.READ_TOOLS, compression_enabled=True)
        agent.run_conversation.return_value = {"completed": True, "final_response": "checked"}
        cls = Mock(return_value=agent)
        with patch.object(native, "approve", return_value=True):
            result = native.delegate(cls, self.opts, self.work, ["inspect tests", "inspect docs"])
        self.assertEqual(result.count("checked"), 2)
        self.assertEqual(cls.call_count, 2)
        for call in cls.call_args_list:
            self.assertEqual(call.kwargs["enabled_toolsets"], ["cogbot_read"])
            self.assertTrue(call.kwargs["skip_memory"])
            self.assertLessEqual(call.kwargs["max_iterations"], 8)
        with self.assertRaises(ValueError):
            native.delegate(cls, self.opts, self.work, ["x"] * 4)

    def test_noninteractive_deny(self):
        with patch.object(sys.stdin, "isatty", return_value=False), patch.object(subprocess, "run") as run:
            with self.assertRaises(ValueError):
                native.terminal(self.work, [sys.executable, "--version"])
            run.assert_not_called()
            cls = Mock()
            self.assertIn("declined", native.delegate(cls, self.opts, self.work, ["task"]))
            cls.assert_not_called()

    def test_terminal_approved_copy(self):
        self.work.sandbox = "host"
        for stream in (sys.stdin, sys.stderr, sys.stdout):
            self.enterContext(patch.object(stream, "isatty", return_value=True))
        self.work.edit("example.txt", "original", "proposed")
        command = [sys.executable, "-c",
                   "from pathlib import Path; p=Path('example.txt');print(p.read_text());p.write_text('test')"]
        with patch("builtins.input", return_value="cancel"), self.assertRaisesRegex(ValueError, "declined"):
            native.terminal(self.work, command)
        with patch("builtins.input", return_value="run"):
            self.assertIn("exit 0\nproposed", native.terminal(self.work, command))
        self.assertEqual((self.work.root / "example.txt").read_text(), "original")

    def test_no_secrets_in_notes(self):
        self.opts.keys.set("local", "test-private-token")
        with self.assertRaisesRegex(ValueError, "credentials"):
            native.remember("save test-private-token", self.opts)

    def test_lite_never_imports_hermes(self):
        self.opts.runtime = "portable"
        with self.assertRaisesRegex(ValueError, "full Hermes"):
            native.commands("/mcp", "connect", self.work, self.opts)
