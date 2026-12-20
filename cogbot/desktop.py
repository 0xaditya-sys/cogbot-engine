"""Dedicated Chromium app window with a per-launch profile and server lifetime."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def executable():
    candidates = []
    if os.name == "nt":
        for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            if os.environ.get(key):
                candidates.extend(Path(os.environ[key]) / path for path in (
                    "Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"))
    elif sys.platform == "darwin":
        for app in ("Google Chrome", "Microsoft Edge", "Chromium"):
            candidates.append(Path(f"/Applications/{app}.app/Contents/MacOS/{app}"))
    else:
        for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            if path := shutil.which(name):
                candidates.append(Path(path))
    for candidate in candidates:
        if candidate.is_absolute() and candidate.is_file():
            return str(candidate)
    raise ValueError("Install Edge, Chrome or Chromium for desktop mode, or use cogbot web.")


def window(url):
    browser = executable()
    with tempfile.TemporaryDirectory(prefix="cogbot-desktop-", ignore_cleanup_errors=True) as profile:
        args = [browser, "--user-data-dir=" + profile, "--no-first-run", "--no-default-browser-check",
                "--disable-extensions", "--disable-background-mode", "--disable-sync",
                "--class=Cogbot", "--window-size=1380,900", "--app=" + url]
        with subprocess.Popen(args, cwd=profile, stdin=subprocess.DEVNULL) as process:
            try:
                return process.wait()
            except KeyboardInterrupt:
                process.terminate()
                raise
