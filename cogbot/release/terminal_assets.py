"""Bundle the terminal client at build time. The running app needs no CDN."""
from pathlib import Path
import shutil
import subprocess
import tempfile

dest = Path(__file__).resolve().parents[1] / "dashboard"
with tempfile.TemporaryDirectory() as d:
    subprocess.run([shutil.which("npm"), "install", "--ignore-scripts", "--no-audit", "--no-fund",
                    "--prefix", d, "@xterm/xterm@5.5.0"], check=True)
    base = Path(d)/"node_modules"/"@xterm"/"xterm"
    for src, target in (("lib/xterm.js","xterm.js"),("css/xterm.css","xterm.css"),("LICENSE","xterm-LICENSE.txt")):
        shutil.copyfile(base/src, dest/target)
