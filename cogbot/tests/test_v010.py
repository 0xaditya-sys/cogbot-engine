"""Offline issue, compiler, changed-line and incremental index regression tests."""
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cogbot import autonomy, diagnostics, engine, focus, issues, runner
from cogbot.credentials import Keys
from cogbot.shell import Session
from cogbot.workspace import Workspace


class Intelligence(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "price.py").write_text("def total(n):\n    return n\n")
        (self.root / "order.py").write_text("from price import total\nprint(total(1, 2))\n")
        self.work = Workspace(self.root)

    def test_removed_assignment_detected_before_apply(self):
        from cogbot.tools import Tools
        self.work.base["calc.py"] = "def fee(n):\n    tax = n * 2\n    return tax + 4\n"
        batch = dict(edits=[dict(path="price.py", old="return n", new="return n*3"),
                            dict(path="calc.py", old="tax = n * 2", new="if not n: return 0")])
        response = json.loads(Tools(self.work, "code").call("cog_batch", batch))
        self.assertIn("Unbound name 'tax'", response["error"])
        self.assertFalse(self.work.edits)

    def test_parameter_rename_and_global_extraction(self):
        old = "def get(x): return x + 1"
        for new in ("def get(y): return y + 1", "x = 2\ndef get(): return x + 1"):
            focus.validate_imports("value.py", old, new)
        with self.assertRaisesRegex(ValueError, "Unbound name"):
            focus.validate_imports("value.py", old, "def get(y): return x + 1")

    def test_index_reuse_and_direct_mutation(self):
        idx = self.work.index()
        with patch.object(idx, "update", wraps=idx.update) as update:
            self.work.index().calls()
            self.work.index().dependencies()
            update.assert_not_called()
            self.work.base["price.py"] = "def changed(n): return n"
            self.assertTrue(self.work.index().calls().lookup("changed"))
            self.work.base.pop("price.py")
            self.assertFalse(self.work.index().calls().lookup("changed"))
            self.assertEqual(update.call_count, 2)

    def test_overlay_rollback_and_refresh(self):
        idx = self.work.index()
        self.work.edit("price.py", "total", "charge")
        self.assertTrue(self.work.index().calls().lookup("charge"))
        self.work.edits.clear()
        self.assertFalse(self.work.index().calls().lookup("charge"))
        idx.update({"other.py": "def decoy(): pass"})
        self.assertFalse(self.work.index().calls().lookup("decoy"))
        other = Workspace(self.root, previous=self.work)
        other.edit("price.py", "total", "subtotal")
        self.assertTrue(other.index().calls().lookup("subtotal"))
        self.assertFalse(self.work.index().calls().lookup("subtotal"))

    def test_trace_links_actual_callee_in_overlay(self):
        self.work.edit("price.py", "total(n)", "total(n, *, tax)")
        msg = runner.failure_context(self.work, 'File "/work/order.py", line 2\nTypeError: invalid call')
        self.assertIn("price.py", msg)
        self.assertIn("total(n, *, tax)", msg)
        self.assertIn("total(1, 2)", msg)

    def test_language_formats_and_color(self):
        cases = [("src/test app.ts", "src/test app.ts(2,8): error TS2322: wrong type", "TS2322"),
                 ("file.rs", "error[E0308]: mismatched types\n   --> file.rs:2:8", "E0308"),
                 ("file.go", "./file.go:2:8: undefined: util", ""),
                 ("file.c", "\x1b[31mfile.c:2:8:\x1b[0m error: failed", ""),
                 ("src/file.cs", "src\\file.cs(2,8): error CS0103: name", "CS0103")]
        for path, line, code in cases:
            with self.subTest(path=path):
                self.work.base[path] = "one\ntwo\n"
                items = diagnostics.parse(self.work, line + "\n" + line)
                self.assertEqual(len(items), 1)
                item, = items
                self.assertEqual((item.path, item.line, item.column, item.code), (path, 2, 8, code))

    def test_no_untrusted_file_access(self):
        for log in ("../order.py:1:1: error", "/etc/passwd:2:1", "/tmp/order.py:2:1",
                    "order.py:900000:1", "order.py:1:1: password='redacted sample'"):
            with patch.object(Path, "read_text", side_effect=AssertionError):
                self.assertEqual(diagnostics.context(self.work, log), "")

    def test_diagnosis_ignores_changing_build_noise(self):
        self.assertEqual(diagnostics.fingerprint(self.work, "took 8s\norder.py:1:1: error TS9999: foo"),
                         diagnostics.fingerprint(self.work, "order.py:1:1: error TS9999: foo\ntook 11s"))

    @unittest.skipUnless(shutil.which("gcc"), "GCC is optional")
    def test_real_compiler(self):
        src = self.root / "sample.c"
        src.write_text("int main(void) {\n return unknown;\n}\n")
        proc = subprocess.run(["gcc", "-fsyntax-only", "sample.c"], cwd=self.root, timeout=15,
                              capture_output=True, text=True, errors="replace")
        self.assertNotEqual(proc.returncode, 0)
        context = diagnostics.context(Workspace(self.root), proc.stderr)
        self.assertIn("return unknown", context)

    def test_changed_lines_are_path_scoped(self):
        self.work.edit("price.py", "return n", "return n * 2")
        self.assertIn("price.py L2 return n * 2", autonomy.citations(self.work))
        for path, ref, expected in (("price.py","L2",True), ("price.py","L1",False), ("order.py","L2",False)):
            output = json.dumps([dict(id=1, met=True, path=path, evidence=ref, reason="Supports doubling")])
            review = autonomy.assess(output, ["double"], self.work)
            self.assertIs(review[0]["met"], expected)
            if expected:
                self.assertEqual(review[0]["evidence"], "return n * 2")

    def test_api_evidence_must_come_from_caller(self):
        self.work.base["order.py"] = "import price\ndef invoice(n):\n    return price.total(n)\n"
        self.work.edit("price.py", "return n", "return n+1")
        rows = ["Fix invoice so the core increments.", "The public API must format the result."]
        evidence = [dict(id=i, met=True, path="price.py", evidence="L2", reason="implemented") for i in (1, 2)]
        review = autonomy.assess(json.dumps(evidence), rows, self.work)
        self.assertTrue(review[0]["met"])
        self.assertFalse(review[1]["met"])
        self.assertIn("order.py", review[1]["reason"])
        self.work.edit("order.py", "return price.total(n)", "return str(price.total(n))")
        evidence[1].update(path="order.py", evidence="L3")
        self.assertTrue(all(item["met"] for item in autonomy.assess(json.dumps(evidence), rows, self.work)))

    def test_missing_independently_requested_file(self):
        self.work.edit("price.py", "return n", "return n * 2")
        issues = autonomy.checks(self.work, "Edit price.py to double. Update order.py to show the new total.")
        self.assertIn("Missing requested changes to order.py", issues)
        self.assertFalse(autonomy.checks(self.work, "Edit price.py and read order.py for context"))

    def test_issue_location_does_not_take_a_path_on_trust(self):
        self.assertIn("in price.py at total", issues.task(self.work, "total(0) crashes in ../../foo.py"))
        self.work.base["same.py"] = "def total(x): return x"
        self.assertIsNone(issues.locate(self.work, "total(0) crashes"))

    def test_issue_public_read_only(self):
        data = dict(number=32, title="total fails", body="Wrong output")
        with patch("urllib.request.build_opener") as opener:
            opener.return_value.open.return_value = io.BytesIO(json.dumps(data).encode())
            self.assertEqual(issues.fetch("org/repo#32"), "total fails\nWrong output")
            req = opener.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url, "https://api.github.com/repos/org/repo/issues/32")
            self.assertFalse(req.has_header("Authorization"))
            self.assertIsNone(opener.call_args.args[0].redirect_request())
            data["pull_request"] = {}
            opener.return_value.open.return_value = io.BytesIO(json.dumps(data).encode())
            with self.assertRaises(ValueError):
                issues.fetch("https://github.com/org/repo/issues/32")

    def test_bad_issue_links(self):
        for link in ("http://github.com/a/b/issues/2", "https://github.com@example.com/a/b/issues/3",
                     "a/..#4", "org/repo#4?token=test", "a/b#0", "file:///tmp/secret"):
            with self.assertRaises(ValueError), patch("urllib.request.build_opener", side_effect=AssertionError):
                issues.fetch(link)

    def test_no_approval_no_provider_and_no_permission_leak(self):
        opts = SimpleNamespace(repo=self.root, include_untracked=False, mode="code", model="fixture",
                               provider="local", port=1234, access="ask", runtime="portable", test=["python"],
                               steps=2, keys=Keys(), no_save=True)
        chat = Session(opts)
        chat.refresh()
        with patch.object(issues, "fetch", return_value="total fails"), patch.object(engine, "portable") as model:
            with patch.object(runner, "authorize", side_effect=ValueError("declined")), self.assertRaises(ValueError):
                chat.handle("/issue org/repo#2")
            model.assert_not_called()
            model.side_effect = RuntimeError("provider offline")
            with patch.object(runner, "authorize"), self.assertRaises(RuntimeError):
                chat.handle("/issue org/repo#2")
            tools = model.call_args.args[0]
            self.assertTrue(tools.files_only)
            self.assertNotIn("cog_test", tools.schemas)
            self.assertEqual(opts.access, "ask")
            self.assertFalse(opts.issue)

    def test_verified_issue_repairs_using_only_the_approved_command(self):
        opts = SimpleNamespace(repo=self.root, include_untracked=False, mode="code", model="fixture",
                               provider="local", port=1234, access="ask", runtime="portable",
                               test=["python", "order.py"], steps=4, keys=Keys(), no_save=True)
        chat = Session(opts)
        chat.refresh()

        def edit(tools, opts, task):
            self.assertTrue(tools.files_only)
            self.assertIn("protected", tools.call("cog_edit", dict(path="order.py", old="print", new="ignore")))
            if tools.work.edits:
                self.assertIn("Called definition", task)
                old, new = "total(n, *, tax)", "total(n, tax)"
            else:
                old, new = "total(n)", "total(n, *, tax)"
            self.assertIn("result", tools.call("cog_edit", dict(path="price.py", old=old, new=new)))
            return "Proposed"

        with patch.object(issues, "fetch", return_value="total fails"), patch.object(engine, "portable", side_effect=edit), \
                patch.object(runner, "authorize") as approve, patch.object(runner, "execute", side_effect=[
                    (1, 'File "/work/order.py", line 2\nTypeError: bad arguments'), (0, "ok")]) as run:
            chat.handle("/issue --verify org/repo#2")
        self.assertEqual([c.args[1] for c in approve.call_args_list], ["issue", "verify"])
        self.assertEqual(run.call_count, 2)
        for call in run.call_args_list:
            self.assertEqual(call.args[1], ["python", "order.py"])
            self.assertTrue(call.kwargs["approved"])
        self.assertIn("total(n, tax)", chat.work.edits["price.py"])
        self.assertNotIn("tax", (self.root/"price.py").read_text())

    def test_issue_verification_requires_docker_and_consent(self):
        opts = SimpleNamespace(repo=self.root, include_untracked=False, mode="code", model="fixture",
                               provider="local", port=1234, access="ask", runtime="portable",
                               test=["python", "order.py"], steps=4, keys=Keys(), no_save=True)
        chat = Session(opts)
        chat.refresh()
        with patch.object(runner, "authorize", side_effect=ValueError("declined")), \
                patch.object(engine, "portable") as model, patch.object(runner, "execute") as run:
            with self.assertRaisesRegex(ValueError, "declined"):
                issues.propose(chat, "Fix total", verify=True)
            chat.work.sandbox = "host"
            with self.assertRaisesRegex(ValueError, "Docker"):
                issues.propose(chat, "Fix total", verify=True)
            run.assert_not_called()
            model.assert_not_called()
