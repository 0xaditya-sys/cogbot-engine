"""Targeted retrieval and proposal feedback without network or a model."""
import json
from pathlib import Path
import tempfile
import unittest

from cogbot.focus import snippets, ground
from cogbot.tools import Tools
from cogbot.workspace import Workspace


class Focus(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        source = "# skip this\n"*250 + (
            "class Worker:\n    def render(self):\n        return 7\n\n"
            "class Other:\n    def render(self):\n        return 8\n\n"
            "def once():\n    return Worker()\n")
        (root/"module.py").write_bytes(source.replace("\n", "\r\n").encode())
        (root/"config.py").write_text('password = "excluded-example"\n')
        (root/"sample.ts").write_text("export function showValue() { return 1; }\n")
        self.work = Workspace(root)
        self.tools = Tools(self.work, "code")

    def test_qualified_symbols_and_wrapper(self):
        sample = snippets(self.work, "Change Worker.render in module.py")
        self.assertIn("return 7", sample)
        self.assertNotIn("return 8", sample)
        self.assertNotIn("skip this", sample)
        self.assertIn("class Worker:", snippets(self.work, "Edit module.py once"))
        self.assertIn("return 1", snippets(self.work, "sample.ts showValue"))

    def test_exact_paths_only(self):
        for task in ["please fix render", "config.py", "../module.py", "other/module.py"]:
            self.assertEqual(ground(self.work, task), task)
        self.work.edit("module.py", "return 7", "return 43")
        self.assertIn("return 43", snippets(self.work, "module.py Worker.render"))

    def test_crlf_and_errors(self):
        self.work.edit("module.py", "render(self):\n        return 7", "a(self):\n        return 23")
        self.assertIn("a(self):\r\n        return 23", self.work.edits["module.py"])
        with self.assertRaisesRegex(ValueError, "Closest line"):
            self.work.edit("module.py", "return 234", "return 1")
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            self.work.edit("module.py", "return", "yield")

    def test_invalid_edit_rejected_and_overlay_preserved(self):
        self.work.edit("module.py", "return 8", "return 4")
        before = self.work.edits.copy()
        result = self.tools.call("cog_edit", {"path":"module.py", "old":"return 7", "new":"bad("})
        self.assertIn("Invalid Python", json.loads(result)["error"])
        self.assertEqual(self.work.edits, before)

    def test_invalid_patch_restores_entire_batch(self):
        diff = ("--- /dev/null\n+++ b/test.txt\n@@ -0,0 +1 @@\n+example\n"
                "--- /dev/null\n+++ b/new.py\n@@ -0,0 +1 @@\n+broken(\n")
        result = self.tools.call("cog_patch", {"patch":diff})
        self.assertIn("Invalid Python", json.loads(result)["error"])
        self.assertFalse(self.work.edits)

    def test_reject_new_shadowed_cases(self):
        source = ('def status(value):\n    if value in {"running", "waiting"}: return 1\n'
                  '    if value in {"stopped", "waiting"}: return 0\n')
        edit = dict(path="status.py", old="", new=source)
        result = json.loads(self.tools.call("cog_edit", edit))
        self.assertIn("waiting", result["error"])
        self.assertFalse(self.work.edits)
        edit["new"] = source.replace('"running", "waiting"', '"running", "starting"')
        self.assertIn("result", json.loads(self.tools.call("cog_edit", edit)))
