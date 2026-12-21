"""Cross-surface proposal review and history tests."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from cogbot import refactor, sessions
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
        for removed in (1, 2, 3):  # Caller, source and destination.
            with self.assertRaises(ValueError):
                self.select("reject", removed)
            self.assertEqual(self.w.edits, original)
            self.assertIn("price.py", self.w.index().dependencies().forward["cart.py"])

    def test_new_module_is_not_removed_from_under_caller(self):
        self.w.edit("new.py", "", "FEE = 3\n")
        self.w.edit("cart.py", "bill = total(2)", "from new import FEE\nbill = total(2) + FEE")
        with self.assertRaisesRegex(ValueError, "still requires"):
            self.select("keep", 1)
        self.assertIn("new.py", self.w.edits)

    def test_move_with_no_imports(self):
        refactor.move(self.w, "a.txt", "b.txt")
        with self.assertRaisesRegex(ValueError, "both sides"):
            self.select("keep", 1)
        self.assertIn("b.txt", self.w.edits)

    def test_edited_move_stays_linked_after_resuming(self):
        refactor.move(self.w, "a.txt", "b.txt")
        self.w.edit("b.txt", "first", "different")
        key = self.save_chat()
        self.request("resume", id=key)
        with self.assertRaisesRegex(ValueError, "both sides"):
            self.select("reject", 2)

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

    def save_chat(self):
        self.session.messages = [dict(role="user", content="Build a basket"),
                                 dict(role="assistant", content="Check the delivery threshold")]
        self.session.checkpoint()
        return self.session.session_id

    def test_fork_switch_and_pending_isolation(self):
        self.w.edit("a.txt", self.old, self.new, whole=True)
        original = self.save_chat()
        child = self.request("fork")
        self.assertNotEqual(child["session"], original)
        self.assertEqual(child["parent"], original)
        self.select("keep", 2)
        self.assertEqual(self.w.edits["a.txt"], self.old.replace("last", "end"))
        self.request("resume", id=original)
        self.assertEqual(self.session.work.edits["a.txt"], self.new)
        self.assertIsNone(self.session.parent_id)
        self.request("resume", id=child["session"])
        self.assertEqual(self.session.parent_id, original)
        self.assertEqual(self.session.work.edits["a.txt"], self.old.replace("last", "end"))
        self.assertEqual(self.a.read_bytes(), self.old.encode())

    def test_failure_switch_preserves_proposal(self):
        self.w.edit("a.txt", self.old, self.new, whole=True)
        original = self.save_chat()
        with self.assertRaises(ValueError):
            self.request("resume", id="000000000000")
        self.assertIs(self.session.work, self.w)
        self.assertEqual(self.session.session_id, original)
        self.assertEqual(self.w.edits["a.txt"], self.new)
        self.w.edit("a.txt", "start", "external")
        with self.assertRaisesRegex(ValueError, "Session changed"):
            self.request("resume", id=original)
        self.assertIs(self.session.work, self.w)

    def test_history_matches_assistant_excludes_edits_and_sensitive(self):
        self.w.edit("a.txt", "first", "pending only")
        original = self.save_chat()
        def history(query):
            return self.app.request(dict(action="history", rev=self.app.revision, text=query))
        self.assertEqual(history("pending only"), [])
        self.assertEqual(history("THRESHOLD")[0]["role"], "assistant")
        self.assertEqual(history("basket")[0]["id"], original)
        self.assertEqual(self.app.revision, 0)
        self.opts.keys.session["local"] = "delivery threshold"
        self.assertEqual(history("basket"), [])
        self.opts.no_save = True
        for operation in [lambda: history("basket"), self.session.fork]:
            with self.assertRaises(ValueError):
                operation()

    def test_cli_fork_and_redo_isolation(self):
        self.w.edit("a.txt", self.old, self.new, whole=True)
        original = self.save_chat()
        self.select("keep", 1)
        self.session.handle("/fork")
        self.assertEqual(self.session.parent_id, original)
        self.assertFalse(self.r.sync(self.w)["undo"])
        self.session.handle("/history threshold")
