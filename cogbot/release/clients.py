"""Build local-install SDK archives and exercise both installed packages in clean paths."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parents[1]
ROOT = SOURCE.parent
sys.path.insert(0, str(ROOT))
from cogbot import __version__ as version

out = ROOT/"release-out"
with tempfile.TemporaryDirectory() as temp:
    cwd = Path(temp)
    def run(*cmd):
        subprocess.run(cmd, cwd=cwd, check=True)
    shutil.copy(SOURCE/"sdk.py", cwd/"cogbot_sdk.py")
    shutil.copy(ROOT/"LICENSE", cwd/"LICENSE")
    (cwd/"pyproject.toml").write_text(f"""[build-system]
requires = ["setuptools==80.9.0", "wheel==0.45.1"]
build-backend = "setuptools.build_meta"

[project]
name = "cogbot-sdk"
version = "{version}"
requires-python = ">=3.11"

[tool.setuptools]
py-modules = ["cogbot_sdk"]
""")
    run(sys.executable, "-m", "pip", "wheel", "--no-deps", ".", "-w", str(out))
    wheel = out/f"cogbot_sdk-{version}-py3-none-any.whl"
    run(sys.executable, "-m", "pip", "install", "--no-deps", "--target", "installed", str(wheel))
    run(sys.executable, "-I", "-c", "import sys; sys.path.insert(0,'installed'); from cogbot_sdk import Cogbot")
    run("npm", "install", "--no-audit", "--no-fund", "--ignore-scripts", "typescript@5.9.3")
    run(str(cwd/"node_modules/.bin/tsc"), str(SOURCE/"sdk.ts"), "--strict", "--declaration", "--target",
        "es2022", "--module", "commonjs", "--outDir", "client")
    shutil.copy(ROOT/"LICENSE", cwd/"client/LICENSE")
    (cwd/"client/package.json").write_text(json.dumps(dict(name="cogbot-sdk", version=version,
        main="sdk.js", types="sdk.d.ts", engines={"node":">=22"})))
    run("npm", "pack", "./client", "--ignore-scripts", "--pack-destination", str(out))
    archive = out/f"cogbot-sdk-{version}.tgz"
    run("npm", "install", "--no-audit", "--no-fund", "--ignore-scripts", str(archive))
    run("node", "-e", "if(typeof require('cogbot-sdk').Cogbot !== 'function')process.exit(1)")
    with (out/"SHA256SUMS").open("a", encoding="ascii") as manifest:
        for path in (wheel, archive):
            manifest.write(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n")
