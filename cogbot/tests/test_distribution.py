import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import tempfile

from cogbot import manage as m, onboarding, settings
from cogbot.credentials import Keys


class Distribution(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        for mock in (patch.object(m, "root", return_value=d / "managed"),
                     patch.object(m, "launcher", return_value=d / "bin/cogbot"),
                     patch.object(settings, "preferences", return_value=d / "user/settings.json")):
            mock.start()
            self.addCleanup(mock.stop)
        self.a = "0.6.0-" + "a"*12
        self.b = "0.6.1-" + "b"*12

    def test_untrusted_slot(self):
        for slot in ["../home", None, self.a+"/other", "v0.6.1", "legacy"]:
            with self.assertRaises(ValueError):
                m.slot_path(slot)
        for tag in ("../main", "v0.7.0-rc.1", "v0.6.0/upload"):
            with self.assertRaises(ValueError):
                m.versions(tag)
        self.assertGreater(m.versions("v0.10.0"), m.versions("v0.9.99"))

    def test_windows_launcher_resume_offset(self):
        with patch.object(m, "WIN", True):
            versions = ("0.9.0", "0.10.1", "0.10.11", "10.100.101")
            folders = [m.slot_path(v + "-" + "a"*12) for v in versions]
            scripts = [m.shell_bytes(folder) for folder in folders]
            prefix = scripts[0].split(b'set "COGBOT_SLOT=', 1)[0]
            old = [prefix + (f'"{m.python(folder)}" -I -X utf8 "{folder / "cogbot/start.py"}"'
                             .replace("%", "%%") + " %*\r\n").encode() for folder in folders[:2]]
        check = b"if not %ERRORLEVEL%"
        offsets = {script.index(check) for script in scripts}
        self.assertEqual(len(offsets), 1)
        # A pre-fix launcher has no padding after the argument list.
        self.assertEqual(offsets, {len(old[1])})
        for offset in map(len, old):
            for new in scripts:
                self.assertTrue(new[offset:].lstrip().startswith(check))

    def test_verify_asset(self):
        asset = dict(name=m.BUNDLE, digest="sha256:"+hashlib.sha256(b"payload").hexdigest())
        release = dict(tag_name="v0.6.1", assets=[asset])
        with patch.object(m, "fetch", return_value=b"payload") as download:
            self.assertEqual(m.verified_bundle(release), b"payload")
            self.assertEqual(download.call_args.args[0], m.RELEASES+"v0.6.1/"+m.BUNDLE)
            download.return_value = b"corrupt"
            with self.assertRaisesRegex(ValueError, "mismatch"):
                m.verified_bundle(release)
            asset["digest"] = ""
            with self.assertRaisesRegex(ValueError, "digest"):
                m.verified_bundle(release)

    def test_previous_version_verified_before_switch(self):
        m.activate(self.b, self.a, False)
        old = m.launcher().read_bytes()
        with patch.object(m, "verify", side_effect=ValueError("bad")), self.assertRaises(ValueError):
            m.rollback()
        self.assertEqual(old, m.launcher().read_bytes())
        self.assertEqual(m.state()["current"], self.b)
        with patch.object(m, "verify") as check:
            m.rollback()
            check.assert_called_once_with(m.slot_path(self.a))
            self.assertEqual(m.state()["current"], self.a)
            self.assertEqual(m.state()["previous"], self.b)

    def test_avoid_replacing_foreign_command(self):
        m.atomic(m.launcher(), b"another command")
        with self.assertRaises(ValueError):
            m.activate(self.a, None, False)
        self.assertEqual(m.launcher().read_bytes(), b"another command")

    def test_uninstall_keeps_user_data(self):
        settings.save("local", "model-1", None)
        m.activate(self.a, None, False)
        with patch.object(m, "WIN", False):
            m.activate(self.a, None, False)
            m.uninstall(True)
        self.assertFalse(m.root().exists())
        self.assertEqual(settings.load()[1], "model-1")

    def test_update_offline_and_daily(self):
        with patch.object(m, "managed", return_value=True), patch.object(m, "latest") as latest:
            latest.return_value = {"tag_name": "v0.6.0"}
            m.notification()
            m.notification()
            latest.assert_called_once()
            (m.root()/"last-check").unlink()
            latest.side_effect = OSError()
            m.notification()

    def test_setup_no_network_without_opt_in(self):
        opts = SimpleNamespace(keys=Keys(), provider="ollama", model=None, access="ask", port=None)
        with patch("builtins.input", side_effect=["local", "8888", "model-1", "files", "n"]), \
                patch.object(onboarding.providers, "probe") as probe:
            onboarding.setup(opts)
            probe.assert_not_called()
        self.assertEqual(settings.load(), ("local", "model-1", 8888))
        self.assertEqual(onboarding.access(), "files")
        self.assertEqual(set(json.loads(settings.preferences().read_bytes())), {"model", "provider", "port"})
        settings.preferences().with_name("permissions.json").write_text("broken")
        self.assertEqual(onboarding.access(), "files")

    def test_windows_cleanup_requires_confirmed_invocation(self):
        with patch.object(m, "WIN", True), patch.dict("os.environ", {"COGBOT_REMOVE_ID": "1-2-3"}):
            m.activate(self.a, None, False)
            marker = m.root() / "remove-1-2-3"
            with patch("builtins.input", return_value=""):
                m.uninstall(False)
            self.assertFalse(marker.exists())
            m.uninstall(True)
            self.assertTrue(marker.is_file())
            lines = m.launcher().read_text()
            self.assertLess(lines.index("python.exe"), lines.index("rmdir"))
            self.assertLess(lines.index("rmdir"), lines.index("Remove-Item"))
            self.assertIn("remove-%COGBOT_REMOVE_ID%", lines)
