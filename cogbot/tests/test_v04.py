"""Incremental repository analysis, streaming, checkpoint and patch regressions."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cogbot import sessions, streaming, engine
from cogbot.credentials import Keys
from cogbot.patches import stage
from cogbot.shell import Session
from cogbot.tools import Tools
from cogbot.workspace import Workspace


DIFF = """--- a/lib.py
+++ b/lib.py
@@ -1,2 +1,2 @@
 def double(x):
-    return x
+    return x * 2
--- /dev/null
+++ b/tests/test.py
@@ -0,0 +1,2 @@
+from lib import double
+assert double(4) == 8
"""


class Project(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name) / "example"
        self.root.mkdir()
        self.source = self.root / "lib.py"
        self.source.write_bytes(b"def double(x):\r\n    return x\r\n")
        (self.root / "ui.ts").write_text("export const openFilePicker = () => 1;\n")
        (self.root / ".env").write_text("should not appear")
        self.enterContext(patch.object(Path, "home", return_value=Path(home.name)))
        self.work = Workspace(self.root)
        self.opts = SimpleNamespace(provider="local", model="demo", port=1234, keys=Keys(),
                                    include_untracked=False, runtime="portable", repo=self.root,
                                    test=None, mode="code", steps=4)
        self.out = self.enterContext(redirect_stdout(io.StringIO()))
        self.chat = Session(self.opts)
        self.chat.refresh()

    def test_warm_index_and_overlay(self):
        idx = self.work.index()
        self.assertEqual(idx.changed, 2)
        self.assertIn("openFilePicker:1", idx.search("file picker"))
        self.assertNotIn(".env", idx.rows)
        with patch.object(Path, "read_bytes", side_effect=AssertionError("Re-read unchanged file")):
            warm = Workspace(self.root, previous=self.work)
            self.assertEqual(warm.reused, 2)
            self.assertEqual(warm.index().changed, 0)
        warm.edit("lib.py", "double", "multiply")
        self.assertIn("multiply:1", warm.index().search("multiply"))
        self.assertNotIn("lib.py", warm.index().search("double"))
        warm.edits.clear()
        self.assertIn("double:1", warm.index().search("double"))

    def test_refresh_add_change_and_remove(self):
        self.work.index()
        self.source.write_text("def triple(x): return x * 3\n")
        (self.root / "ui.ts").unlink()
        (self.root / "other.rs").write_text("pub fn fresh() {}")
        new = Workspace(self.root, previous=self.work)
        self.assertEqual(new.index().changed, 2)
        self.assertIn("fresh:1", new.index().search("fresh"))
        self.assertNotIn("ui.ts", new.index().rows)
        self.assertIn("triple", new.index().search("triple"))
        self.assertFalse(new.index().search("double"))

    def test_patch_approval_and_line_endings(self):
        reply = Tools(self.work, "code").call("cog_patch", {"patch": DIFF})
        self.assertIn("Proposed", reply)
        self.assertFalse((self.root / "tests").exists())
        self.assertNotIn(b"* 2", self.source.read_bytes())
        self.work.apply()
        self.assertEqual(self.source.read_bytes(), b"def double(x):\r\n    return x * 2\r\n")
        self.assertEqual((self.root / "tests/test.py").read_text().splitlines()[1], "assert double(4) == 8")

    def test_multiple_hunks_and_no_newline(self):
        (self.root / "a").write_bytes(b"old\nsame\nlast")
        work = Workspace(self.root)
        stage(work, "--- a/a\n+++ b/a\n@@ -1 +1,2 @@\n-old\n+one\n+two\n@@ -3 +4 @@\n"
              "-last\n\\ No newline at end of file\n+end\n\\ No newline at end of file\n")
        self.assertEqual(work.edits["a"], "one\ntwo\nsame\nend")

    def test_first_newline_preserves_patch_style(self):
        (self.root / "single").write_bytes(b"old")
        work = Workspace(self.root)
        stage(work, "--- a/single\n+++ b/single\n@@ -1 +1,2 @@\n-old\n"
              "\\ No newline at end of file\n+first\r\n+second\r\n")
        self.assertEqual(work.edits["single"], "first\r\nsecond\r\n")

    def test_reject_invalid_patch_atomically(self):
        self.work.edit("ui.ts", "1", "2")
        before = self.work.edits.copy()
        for invalid in ("", DIFF[:-8] + "\n@@", DIFF.replace("tests/test.py", "../outside"),
                        DIFF.replace("tests/test.py", ".env.local"), DIFF.replace("-1,2", "-3,2"),
                        DIFF.replace("return x", "return y"), DIFF.replace("+1,2", "+1,8"),
                        DIFF.replace("b/lib.py", "b/rename.py"), DIFF + "broken\n"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                stage(self.work, invalid)
            self.assertEqual(before, self.work.edits)

    def test_patch_cannot_bypass_review_mode(self):
        for mode in ("review", "plan"):
            tools = Tools(self.work, mode)
            self.assertIn("error", json.loads(tools.call("cog_patch", {"patch": DIFF})))
            self.assertIn("lib.py", tools.call("cog_index", {"query": "double"}))
            self.assertFalse(self.work.edits)

    def test_report_unfulfilled_edit(self):
        with patch.object(engine, "portable", return_value="I fixed the function."):
            self.chat.ask("Edit lib.py and fix the function")
        self.assertIn("No new edits staged", self.out.getvalue())
        self.assertFalse(self.chat.work.edits)

    def test_restore_then_approve(self):
        stage(self.chat.work, DIFF)
        with patch.object(engine, "portable", return_value="Proposed doubling fix"):
            self.chat.ask("double x")
        key = self.chat.session_id
        self.chat.handle("/new")
        self.assertFalse(self.opts.history)
        self.chat.handle("/sessions")
        self.assertIn(key, self.out.getvalue())
        self.chat.handle("/resume")
        self.assertEqual(len(self.opts.history), 2)
        self.assertIn("tests/test.py", self.chat.work.edits)
        self.assertNotIn(b"* 2", self.source.read_bytes())
        with patch("builtins.input", return_value="apply"):
            self.chat.handle("/apply")
        self.assertEqual(sessions.load(self.work, key)["pending"], {})
        self.chat.handle("/clear")
        self.assertFalse(sessions.entries(self.work))

    def test_restore_rejects_stale_and_mismatched_connections(self):
        stage(self.chat.work, DIFF)
        with patch.object(engine, "portable", return_value="Done"):
            self.chat.ask("sample")
        self.chat.handle("/new")
        self.opts.model = "other"
        with self.assertRaisesRegex(ValueError, "same provider"):
            self.chat.handle("/resume")
        self.opts.model = "demo"
        self.source.write_text("external change")
        with self.assertRaisesRegex(ValueError, "stale"):
            self.chat.handle("/resume")
        self.assertFalse(self.chat.work.edits)
        self.assertFalse(self.opts.history)

    def test_isolation_and_opt_out(self):
        self.opts.no_save = True
        with patch.object(engine, "portable", return_value="Nothing"):
            self.chat.ask("check")
        self.assertFalse(sessions.folder(self.work).exists())
        with self.assertRaises(ValueError):
            self.chat.handle("/resume")
        self.assertNotEqual(sessions.folder(self.work), sessions.folder(SimpleNamespace(root=self.root.parent)))
        with self.assertRaises(ValueError):
            sessions.path(self.work, "../bad")

    def test_secret_and_tool_data_excluded(self):
        self.opts.runtime = "hermes"
        self.opts.history = [{"role": "tool", "content": "hidden tool result"}]
        with patch.object(engine, "hermes", return_value="Done"):
            self.chat.ask("example")
        key = self.chat.session_id
        target = sessions.path(self.work, key)
        self.assertNotIn("hidden tool result", target.read_text())
        self.opts.keys.set("openai", "private-sample-key")
        with patch.object(engine, "hermes", return_value="private-sample-key"):
            self.chat.ask("example")
        self.assertFalse(self.chat.saved)
        self.assertNotIn("private-sample-key", target.read_text())
        if os.name != "nt":
            self.assertEqual(target.stat().st_mode & 0o077, 0)

    def test_sensitive_text_is_checked_before_json_escaping(self):
        with patch.object(engine, "portable", return_value='password = "fake-long-value"'):
            self.chat.ask("example")
        self.assertFalse(sessions.entries(self.work))

    def test_no_stream_and_switch(self):
        self.opts.no_stream = True
        with patch.object(engine, "request", return_value={"role": "assistant", "content": "Done"}) as request:
            self.chat.ask("double")
        self.assertIsNone(request.call_args.kwargs["emit"])
        self.assertIn("double:1", request.call_args.args[2]["messages"][0]["content"])
        with patch("cogbot.settings.save"):
            self.chat.handle("/model ollama new")
        self.assertFalse(self.chat.messages)
        self.assertIsNone(self.chat.session_id)


def wire(*events):
    return io.BytesIO("".join(f"data: {json.dumps(e)}\r\n\r\n" for e in events).encode())


class Streaming(unittest.TestCase):
    def test_openai_split_tools(self):
        out = []
        calls = [{"index": 0, "id": "a", "function": {"name": "cog_read", "arguments": '{"path":'}},
                 {"index": 0, "function": {"arguments": '"a", "start": 1}'}}]
        events = [{"choices": [{"delta": {"content": "Hello"}}]}]
        events += [{"choices": [{"delta": {"tool_calls": [c]}}]} for c in calls]
        events.append({"choices": [{"delta": {}, "finish_reason": "tool_calls"}]})
        reply = streaming.assemble(wire(*events), out.append, False)["choices"][0]["message"]
        self.assertEqual(out, ["Hello"])
        self.assertEqual(json.loads(reply["tool_calls"][0]["function"]["arguments"])["path"], "a")

    def test_claude_blocks(self):
        out = []
        stream = wire({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                      {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "ok"}},
                      {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "t"}},
                      {"type": "content_block_delta", "index": 1,
                       "delta": {"type": "input_json_delta", "partial_json": '{"start":1}'}},
                      {"type": "message_delta", "delta": {"stop_reason": "tool_use"}}, {"type": "message_stop"})
        reply = streaming.assemble(stream, out.append, True)
        self.assertEqual(out, ["ok"])
        self.assertEqual(reply["content"][1]["input"], {"start": 1})

    def test_interrupts_and_provider_errors(self):
        for stream in (wire({"choices": [{"delta": {"content": "partial"}}]}), wire({"error": "oops"}),
                       io.BytesIO(b"data: {bad}\n\n")):
            with self.assertRaises(RuntimeError):
                streaming.assemble(stream, lambda text: None, False)

    def test_immediate_and_once(self):
        with redirect_stdout(io.StringIO()) as capture:
            view = streaming.Display()
            view("Hello")
            self.assertEqual(capture.getvalue(), "Hello")
            view(" world!\x1b")
            view.finish("Hello world!\x1b")
            self.assertEqual(capture.getvalue(), "Hello world!\\x1b\n")
