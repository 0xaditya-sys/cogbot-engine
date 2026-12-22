"""Destructive lifecycle tests restricted to clean GitHub-hosted runners."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time

if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
    raise SystemExit("Requires a clean GitHub-hosted runner.")

root = Path(__file__).resolve().parents[2]
out = root / "release-out"
win = os.name == "nt"
home = Path.home()
base = Path(os.environ["LOCALAPPDATA"]) / "Cogbot/managed" if win else home / ".local/share/cogbot/managed"
launcher = home / (".cogbot/bin/cogbot.cmd" if win else ".local/bin/cogbot")
prefs = home / ".cogbot/settings.json"
assert not any(p.exists() for p in (base, launcher, prefs)), "Requires a new user profile"
for line in (out / "SHA256SUMS").read_text().splitlines():
    sha, file = line.split()
    assert hashlib.sha256((out / file).read_bytes()).hexdigest() == sha

with tempfile.TemporaryDirectory(prefix="Project with spaces ") as tmp:
    project = Path(tmp)
    (project / "hello.py").write_text("print('hello')\n")
    (project / "cogbot.py").write_text("raise AssertionError('project import')\n")
    def run(args, user_input="", **options):
        if "stdout" in options or "capture_output" in options or any(str(a).endswith("installed.py") for a in args):
            return subprocess.run(args, cwd=project, text=True, input=user_input, check=True, timeout=480, **options)
        result = subprocess.run(args, cwd=project, text=True, input=user_input, timeout=480, errors="replace",
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **options)
        print(result.stdout)
        result.check_returncode()
        assert "hermes" not in result.stdout.casefold(), "Unexpected upstream branding in installer"

    # Change only the distribution location. Use the real uv download and digest.
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(out))) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        template = (out / ("install.ps1" if win else "install.sh")).read_text(encoding="ascii")
        url = f"http://127.0.0.1:{server.server_port}"
        script, count = re.subn(r"https://github.com/0xaditya-sys/cogbot-engine/releases/download/v[0-9.]+/", url+"/", template)
        assert count == 1
        if win:
            (project / "install.ps1").write_text(script, encoding="ascii")
            run(["powershell.exe", "-NoProfile", "-Command",
                 "$ErrorActionPreference='Stop'; Get-Content -Raw -LiteralPath ./install.ps1 | Invoke-Expression; cogbot version"])
        else:
            run(["sh"], script.replace("--proto '=https'", "--proto '=http,https'"))
        server.shutdown()
    assert launcher.is_file()
    state = json.loads((base / "state.json").read_text())
    slot = base / "versions" / state["current"]
    assert slot.is_dir()
    env = dict(os.environ, PATH=str(launcher.parent)+os.pathsep+os.environ["PATH"], COGBOT_TEST_SLOT=str(slot))
    run([str(launcher), "--version"])
    run([str(launcher), "doctor"])
    run([str(launcher), "setup"], "ollama\n\nsample-model\nask\nn\n")
    saved = prefs.read_bytes()
    assert json.loads(saved)["model"] == "sample-model"
    run([str(launcher), "--plain", "--no-save"], "/status\n/exit\n")
    run([sys.executable, str(root/"cogbot/tests/installed.py")], env=env)
    # Serve a synthetic patch release via the same updater, substituting the
    # transport only. Exercise the real locked sync, activation and rollback.
    interpreter = slot / (".venv/Scripts/python.exe" if win else ".venv/bin/python")
    before = prefs.read_bytes()
    run([str(interpreter), "-I", "-c", """
import hashlib, io, json, sys, zipfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from cogbot import manage as m
name = "cogbot/__init__.py"
prefix, patch = m.__version__.rsplit(".", 1)
# Force a different path length to catch cmd.exe resuming mid-command.
new = prefix + "." + str(int(patch) + 10**len(patch))
buffer = io.BytesIO()
with zipfile.ZipFile(sys.argv[2]) as src, zipfile.ZipFile(buffer, "w") as dest:
    for info in src.infolist():
        content = src.read(info)
        if info.filename == name:
            content = content.replace(m.__version__.encode(), new.encode())
        dest.writestr(info, content)
payload = buffer.getvalue()
tag = "v" + new
metadata = dict(tag_name=tag, assets=[dict(name=m.BUNDLE, digest="sha256:"+hashlib.sha256(payload).hexdigest())])
responses = {m.API: json.dumps(metadata).encode(), m.RELEASES+tag+"/"+m.BUNDLE: payload}
m.fetch = lambda url, *args: responses[url]
m.update()
assert m.state()["current"].startswith(new + "-")
""", str(slot), str(out/"cogbot-engine.zip")])
    assert json.loads((base / "state.json").read_text())["previous"] == state["current"]
    restored = subprocess.run([str(launcher), "rollback"], cwd=project, text=True,
                              capture_output=True, timeout=480)
    print(restored.stdout)
    assert restored.returncode == 0 and not restored.stderr.strip(), restored.stderr
    assert json.loads((base / "state.json").read_text())["current"] == state["current"]
    assert prefs.read_bytes() == before
    run([str(launcher), "uninstall"], "\n")
    assert launcher.exists()
    run([str(launcher), "uninstall", "--yes"])
    for _ in range(90):
        if not base.exists() and not launcher.exists():
            break
        time.sleep(0.5)
    assert not launcher.exists() and not base.exists(), (launcher.exists(), base.exists())
    assert prefs.exists() and json.loads(prefs.read_bytes())["model"]
    print("Clean install, full runtime, setup and data-preserving uninstall passed.")
