"""Local integration tests for the 0.5 CLI. Network and billing free."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cogbot import changes, engine, lsp, runner, streaming, ui
from cogbot.credentials import Keys
from cogbot.shell import Session, HELP
from cogbot.tools import Tools
from cogbot.usage import Usage


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.root = self.home / "Test Project"
        self.root.mkdir()
        self.src = self.root / "main.py"
        self.src.write_bytes(b"def test(): return 1\n")
        self.opts = SimpleNamespace(repo=self.root, mode="code", model="fixture", provider="local",
                                    include_untracked=False, no_save=False, port=1234, runtime="portable",
                                    keys=Keys(), test=["python", "test.py"], steps=4)
        self.chat = Session(self.opts)
        self.chat.refresh()
        self.out = self.enterContext(redirect_stdout(io.StringIO()))

    def propose(self):
        self.chat.work.edit("main.py", "return 1", "return 2")
        self.chat.work.edit("new file.txt", "", "test\n")
        with patch("builtins.input", return_value="apply"):
            self.chat.handle("/apply")
        self.assertIn("return 2", self.src.read_text())

    def test_persistent_undo_creates_and_edits(self):
        self.propose()
        next_chat = Session(self.opts)
        next_chat.refresh()
        next_chat.handle("/checkpoints")
        with patch.object(changes, "authorize") as approval:
            next_chat.handle("/undo")
            approval.assert_called_once()
        self.assertEqual(self.src.read_bytes(), b"def test(): return 1\n")
        self.assertFalse((self.root / "new file.txt").exists())
        self.assertFalse(next_chat.changes.items(next_chat.work))

    def test_stale_undo_is_all_or_nothing(self):
        self.propose()
        (self.root / "new file.txt").write_text("mine")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.chat.handle("/undo")
        self.assertIn("return 2", self.src.read_text())

    def test_no_save_keeps_undo_in_memory(self):
        self.opts.no_save = True
        self.chat = Session(self.opts)
        self.chat.refresh()
        self.propose()
        self.assertFalse(self.chat.changes.folder(self.chat.work).exists())
        with patch.object(changes, "authorize"):
            self.chat.handle("/undo")
        self.assertIn("return 1", self.src.read_text())

    def git(self, *argv):
        return subprocess.check_output(["git", "-C", str(self.root), *argv], text=True).strip()

    def repo(self):
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Cogbot test")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "core.autocrlf", "false")
        self.git("config", "commit.gpgsign", "false")
        self.git("add", "main.py")
        self.git("commit", "-qm", "base")
        self.chat.refresh(force=True)

    def test_git_only_commits_applied_files(self):
        self.repo()
        with patch.object(changes, "authorize"):
            self.chat.handle("/branch feature/small")
            self.assertEqual(self.git("branch", "--show-current"), "feature/small")
            self.chat.handle("/git")
            self.propose()
            (self.root / "unrelated").write_text("mine")
            self.git("add", "unrelated")
            self.chat.handle("/commit Add feature")
            self.assertEqual(self.git("show", "--pretty=", "--name-only", "HEAD").splitlines(),
                             ["main.py", "new file.txt"])
            self.assertEqual(self.git("diff", "--cached", "--name-only"), "unrelated")
            with self.assertRaisesRegex(ValueError, "clean"):
                self.chat.handle("/switch main")
            self.git("commit", "-qm", "unrelated")
            self.chat.handle("/switch main")
            self.assertEqual(self.git("branch", "--show-current"), "main")

    def test_git_does_not_commit_prior_edits(self):
        self.repo()
        self.src.write_text("# mine\ndef test(): return 1\n")
        self.chat.refresh(force=True)
        self.propose()
        with self.assertRaisesRegex(ValueError, "other changes"):
            self.chat.handle("/commit test")
        self.assertEqual(self.git("log", "-1", "--pretty=%s"), "base")

    def test_noninteractive_write_actions_denied(self):
        self.repo()
        with patch.object(sys.stdin, "isatty", return_value=False):
            with self.assertRaisesRegex(ValueError, "interactive"):
                self.chat.handle("/branch other")
            with self.assertRaisesRegex(ValueError, "interactive"):
                self.chat.handle("/fix")
        self.assertEqual(self.git("branch", "--show-current"), "main")

    def test_docker_command_and_no_host_fallback(self):
        args = runner.docker_args("docker", runner.IMAGE, "job", ["echo", "x && exit"])
        self.assertIn("--cap-drop=ALL", args)
        self.assertIn("--network=none", args)
        self.assertIn("--read-only", args)
        self.assertIn("--user=65534:65534", args)
        self.assertIn("--pull=never", args)
        self.assertEqual(args[-1], "x && exit")
        with patch.object(runner.shutil, "which", return_value=None), patch.object(subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "Docker"):
                runner.execute(self.chat.work, ["test"], approved=True)
            run.assert_not_called()
        with self.assertRaises(ValueError):
            runner.docker_args("docker", "--privileged", "bad", ["echo"])

    def test_repair_retests_only_proposals(self):
        def answer(tools, opts, task):
            self.assertTrue(opts.repairing)
            self.assertIn("failed assertion", task)
            self.assertNotIn("cog_test", tools.schemas)
            tools.work.edit("main.py", "return 1", "return 2")
            return "proposed"
        with patch.object(runner, "authorize") as approve, \
                patch.object(runner, "execute", side_effect=[(1, "failed assertion"), (0, "ok")]) as run, \
                patch.object(engine, "portable", side_effect=answer):
            self.chat.handle("/fix 2")
        self.assertEqual(run.call_count, 2)
        approve.assert_called_once()
        self.assertIn("Tests passed", self.out.getvalue())
        self.assertIn("return 1", self.src.read_text())
        self.assertFalse(self.opts.repairing)

    def test_repair_limits_and_host_refusal(self):
        with patch.object(runner, "authorize"), patch.object(runner, "execute", return_value=(1, "fail")) as run, \
                patch.object(engine, "portable", return_value="unchanged"):
            self.chat.handle("/fix 5")
            run.assert_called_once()
        with self.assertRaises(ValueError):
            self.chat.handle("/fix 6")
        self.chat.work.sandbox = "host"
        with self.assertRaisesRegex(ValueError, "Docker"):
            self.chat.handle("/fix")

    def test_lsp_overlay_utf16_and_opt_in(self):
        self.addCleanup(lsp.close)
        script = self.home / "fake_server.py"
        script.write_text('''import json,sys
def reply(i,r):
    data=json.dumps(dict(jsonrpc="2.0",id=i,result=r)).encode()
    sys.stdout.buffer.write(b"Content-Length: %d\\r\\n\\r\\n"%len(data)+data)
    sys.stdout.buffer.flush()
while True:
    n=int(sys.stdin.buffer.readline().split(b":")[1])
    sys.stdin.buffer.readline()
    msg=json.loads(sys.stdin.buffer.read(n))
    if msg["method"]=="initialize": reply(msg["id"],{"capabilities":{}})
    if msg["method"]=="textDocument/didOpen": doc=msg["params"]["textDocument"]
    if msg["method"]=="textDocument/hover": reply(msg["id"],[doc["text"],msg["params"]["position"]])
    if msg["method"]=="exit": break
''')
        work = self.chat.work
        work.edit("main.py", "def test(): return 1", "\U0001f600result")
        server = [sys.executable, "-I", str(script)]
        self.assertNotIn("cog_lsp", Tools(work, "code").schemas)
        tools = Tools(work, "plan", server=server)
        result = json.loads(tools.call("cog_lsp", dict(path="main.py", action="hover", line=1, column=2)))
        self.assertEqual(json.loads(result["result"]), ["\U0001f600result\n", {"line": 0, "character": 2}])
        with self.assertRaises(ValueError):
            lsp.query(work, server, "hover", "../other", 1, 1)

    def test_usage_cost_and_unknown(self):
        usage = self.opts.usage
        usage.record(100, 25)
        self.assertIn("unpriced", usage.report())
        self.chat.handle("/rates 2 8")
        usage.portable({}, {"usage": {"prompt_tokens": 1000, "completion_tokens": 250}})
        self.assertIn("$0.004000", usage.report())
        self.assertIn("1 unpriced", usage.report())
        usage.hermes(SimpleNamespace(session_input_tokens=500, session_output_tokens=200,
                      session_api_calls=2, session_cost_status="unknown",
                      context_compressor=SimpleNamespace(last_prompt_tokens=322, context_length=4096)),
                      {"messages": []}, False)
        self.assertIn("322/4,096", usage.compact())
        self.assertIn("4 calls", usage.report())
        with self.assertRaises(ValueError):
            usage.configure("nan 4")

    def test_usage_stream_trailer(self):
        events = [{"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]},
                  {"choices": [], "usage": {"prompt_tokens": 230, "completion_tokens": 21}}]
        data = "".join("data: " + json.dumps(item) + "\n\n" for item in events)
        result = streaming.assemble(io.BytesIO(data.encode()), lambda text: None, False)
        self.assertEqual(result["usage"], events[1]["usage"])

    def test_layout_and_controls(self):
        self.opts.model = "wide-" + "\u8fd0" * 80 + "\033"
        for w in [20, 36, 52, 65, 66, 80, 108]:
            lines = ui.header(self.chat, w)
            self.assertTrue(all(ui.size(line) <= w for line in lines), lines)
            self.assertNotIn("\033", "".join(lines))
        for cmd in ("/fix", "/lsp", "/usage", "/commit", "/undo", "/branch", "/switch", "/sandbox"):
            self.assertIn(cmd, HELP)
