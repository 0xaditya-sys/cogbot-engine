"""Start the real desktop process on Linux under Xvfb. Wait for the first authenticated UI poll."""
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cogbot import desktop
from cogbot.__main__ import main
from cogbot.dashboard_api import Dashboard

ready = threading.Event()
original = Dashboard.request
spawn = subprocess.Popen


def request(self, data):
    result = original(self, data)
    if data["action"] == "live":
        ready.set()
    return result


def launch(args, *a, **kw):
    proc = spawn(args, *a, **kw)
    if isinstance(args, list) and any(str(x).startswith("--app=") for x in args):
        def stop():
            ready.wait(35)
            proc.terminate()
        threading.Thread(target=stop, daemon=True).start()
    return proc


with tempfile.TemporaryDirectory() as repo, patch.object(Dashboard, "request", request), patch.object(
        desktop.subprocess, "Popen", launch):
    main(["desktop","--lite","--repo",repo])
    assert ready.is_set(), "Desktop did not reach the authenticated workbench"
