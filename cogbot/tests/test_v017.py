"""Cross-surface proposal review and history tests."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from cogbot import refactor, review, sessions
from cogbot.credentials import Keys
from cogbot.dashboard_api import Dashboard


class ProposalReview(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(redirect_stdout(StringIO()))
        self.root = self.home / "demo"
        self.root.mkdir()
        self.a = self.root / "a.txt"
        self.old = "first\r\n" + "".join(f"{n}\r\n" for n in range(18)) + "last"
        self.new = self.old.replace("first","start").replace("last","end")
        self.a.write_bytes(self.old.encode())
        (self.root / "fees.py").write_bytes(b"def total(x): return x\n")
        (self.root / "cart.py").write_bytes(b"from fees import total\nbill = total(2)\n")
        self.opts = SimpleNamespace(repo=self.root, model="small", provider="local", keys=Keys(), mode="code",
                                    steps=5, port=1234, include_untracked=False, no_save=False,
                                    resume=None, runtime="portable", test=None)
        self.app = Dashboard(self.opts)
        self.addCleanup(self.app.close)
        self.session = self.app.session
        self.w = self.session.work
        self.r = self.session.review

    def request(self, action, **data):
        return self.app.request(dict(action=action, rev=self.app.revision, **data))["state"]

    def select(self, decision, *ids):
        return self.request("selectHunks", decision=decision, ids=list(ids))

    def test_select_and_apply_preserves_crlf_and_unterminated_line(self):
        state = self.request("edit", path="a.txt", original=sessions.digest(self.old), text=self.new)
        self.assertEqual([h["id"] for h in state["diff"][0]["hunks"]], [1, 2])
        self.app.verification = self.app.result(True, "old pass")
        self.assertIsNone(self.select("keep", 2)["verification"])
        self.assertEqual(self.w.edits["a.txt"], self.old.replace("last", "end"))
        self.assertEqual(self.a.read_bytes(), self.old.encode())
        self.select("undo")
        self.assertEqual(self.w.edits["a.txt"], self.new)
        self.select("redo")
        self.request("apply", confirm="apply")
        self.assertEqual(self.a.read_bytes(), self.old.replace("last", "end").encode())
        with self.assertRaises(ValueError):
            self.select("undo")

    def test_stale_ui_revisions_and_malformed_selections(self):
        self.request("edit", path="a.txt", original=sessions.digest(self.old), text=self.new)
        with self.assertRaisesRegex(ValueError, "changed"):
            self.app.request(dict(action="selectHunks", rev=0, decision="reject", ids=[1]))
        for ids in ([], [1, 1], [True], ["1"], [0], [-1], [3]):
            with self.assertRaises(ValueError):
                self.select("reject", *ids)
        self.assertEqual(self.w.edits, {"a.txt":self.new})
        self.assertFalse(self.app.state()["review"]["undo"])

    def test_cli_stale_and_undo_divergence(self):
        self.w.edit("a.txt", self.old, self.new, whole=True)
        self.session.handle("/hunks")
        self.w.edit("z.txt", "", "new")
        with self.assertRaisesRegex(ValueError, "/hunks"):
            self.session.handle("/keep 1")
        self.session.handle("/hunks")
        self.session.handle("/keep 1 3")
        self.assertEqual(self.w.edits, {"a.txt": self.old.replace("first", "start"), "z.txt":"new"})
        self.session.handle("/review-undo")
        self.session.handle("/hunks")
        self.session.handle("/reject 3")
        with self.assertRaises(ValueError):
            self.session.handle("/review-redo")
        self.assertEqual(self.w.edits, {"a.txt":self.new})

    def test_selection_cannot_break_move(self):
        refactor.move(self.w, "fees.py", "price.py")
        original = self.w.edits.copy()
        for removed in (1, 3):  # Caller update or destination.
            with self.assertRaises(ValueError):
                self.select("reject", removed)
            self.assertEqual(self.w.edits, original)
            self.assertIn("price.py", self.w.index().dependencies().forward["cart.py"])

    def test_rejecting_caller_of_signature_change_fails_atomically(self):
        self.w.edit("fees.py","total(x)","total(x, tax)")
        self.w.edit("cart.py","total(2)","total(2, 0)")
        original = self.w.edits.copy()
        with self.assertRaises(ValueError):
            self.select("reject",1)
        self.assertEqual(self.w.edits, original)

    def test_empty_deletion_and_new_file_do_not_become_empty_writes(self):
        (self.root/"empty").touch()
        self.session.refresh(force=True)
        work = self.session.work
        work.remove("empty")
        work.edit("z.txt", "", "new\n")
        self.select("keep", 1)
        self.assertEqual(work.edits, {"empty":None})
        self.select("reject",1)
        self.assertFalse(work.edits)
        self.select("undo")
        self.select("undo")
        self.assertEqual(work.edits, {"empty":None,"z.txt":"new\n"})

    def test_no_restore_over_disk_change(self):
        self.w.edit("a.txt", self.old, self.new, whole=True)
        self.select("reject", 1, 2)
        self.a.write_bytes(b"manually edited")
        with self.assertRaisesRegex(ValueError,"changed"):
            self.select("undo")
        self.assertFalse(self.w.edits)
        self.assertEqual(self.a.read_bytes(), b"manually edited")

    def test_replacing_staged_edit_expires_redo(self):
        self.w.edit("a.txt",self.old,self.new,whole=True)
        self.select("reject",1)
        self.select("undo")
        self.w.edit("a.txt", "start", "external")
        with self.assertRaisesRegex(ValueError,"redo"):
            self.select("redo")

    def test_separated_insertion_and_deletion(self):
        after = "extra\r\n" + self.old.removesuffix("last")
        self.w.edit("a.txt", self.old, after, whole=True)
        self.select("keep",1)
        self.assertEqual(self.w.edits["a.txt"],"extra\r\n"+self.old)
        self.select("undo")
        self.select("keep",2)
        self.assertEqual(self.w.edits["a.txt"],self.old.removesuffix("last"))
