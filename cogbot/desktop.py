"""Launch the desktop shell without exposing workspace credentials in process arguments."""
import os
from pathlib import Path
import subprocess
import sys


def command():
    binary = os.environ.get("COGBOT_DESKTOP_PATH")
    if binary:
        path = Path(binary)
        if not path.is_absolute() or not path.is_file():
            raise ValueError("COGBOT_DESKTOP_PATH must be the absolute path to the Cogbot desktop executable.")
        return [str(path)]
    source = Path(__file__).resolve().parent / "desktop_app"
    runtime = source / "node_modules" / "electron" / "dist"
    name = {"win32": "electron.exe", "darwin": "Electron.app/Contents/MacOS/Electron"}.get(sys.platform, "electron")
    if (runtime / name).is_file():
        return [str(runtime / name), str(source)]
    raise ValueError("Install the Cogbot desktop preview and set COGBOT_DESKTOP_PATH to Cogbot.exe, "
                     "or run npm install and npx install-electron inside cogbot/desktop_app in the checkout. For a browser use cogbot web.")


def window(url):
    args = [*command(), "--attached-workspace"]
    env = dict(os.environ, COGBOT_PYTHON=sys.executable)
    with subprocess.Popen(args, cwd=Path(args[0]).parent, stdin=subprocess.PIPE, env=env) as proc:
        try:
            proc.communicate((url+"\n").encode("ascii"))
            return proc.returncode
        except KeyboardInterrupt:
            proc.terminate()
            raise
