"""Build one deterministic runtime archive and two checksum-pinned bootstrap scripts."""
import hashlib
from pathlib import Path
import re
import subprocess
import zipfile

HASHES = {
    "uv-aarch64-apple-darwin.tar.gz": "743f85035a1996ecb350659e01cd9faea9709829be09b1b4b03c73eaf3c9cd73",
    "uv-aarch64-pc-windows-msvc.zip": "09f47edf90726084a70f9426f6e3ca4f46e9bf7cbf23b1716ec64d60b055fae3",
    "uv-aarch64-unknown-linux-gnu.tar.gz": "4bb69cf95ed13f23713bb7bc09f241896ea0c75b7c557e615a20604b82f9c403",
    "uv-x86_64-apple-darwin.tar.gz": "b0f52b0e3945b4107d89024ea38e625683011fbfc05a0d98f9fa2d6dcee28c66",
    "uv-x86_64-pc-windows-msvc.zip": "a38b8d1902b7cfbc76b423ba1bb456f623f42064cdc72628b6075b89afd1019a",
    "uv-x86_64-unknown-linux-gnu.tar.gz": "f68d291c75783122dad58ab77def0e13f3233f358731db5d6d7e8715603b928f"
}
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "release-out"
BASE = "https://github.com/0xaditya-sys/cogbot-engine/releases/download/v"
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT/"cogbot/__init__.py").read_text()).group(1)
if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", VERSION):
    raise SystemExit("A stable version is required for the latest installer.")
OUT.mkdir(exist_ok=True)
EXCLUDE = {"apps", "web", "ui-tui", "website", "tests", "tests-js", "nix", "optional-skills",
           "assets", "evals", "contributors", "docker"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def add(z, name, data):
    entry = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
    entry.external_attr = 0o100644 << 16
    z.writestr(entry, data, zipfile.ZIP_DEFLATED, compresslevel=6)


bundle = OUT / "cogbot-engine.zip"
with zipfile.ZipFile(bundle, "w") as archive:
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    for asset in ("xterm.js", "xterm.css", "xterm-LICENSE.txt"):
        if (ROOT/"cogbot/dashboard"/asset).exists():
            tracked.append("cogbot/dashboard/"+asset)
    for name in sorted(set(tracked)):
        if not name or name.startswith(".") or name.split("/")[0] in EXCLUDE:
            continue
        if name.startswith(("cogbot/tests/", "cogbot/bench/", "cogbot/release/")):
            continue
        file = ROOT / name
        if file.is_file() and not file.is_symlink():
            add(archive, name, file.read_bytes())
    add(archive, "__main__.py", b"from cogbot.manage import bootstrap\nbootstrap()\n")

replacements = {"BASE": BASE + VERSION, "BUNDLE": digest(bundle), "VERSION": VERSION}
for asset, sha in HASHES.items():
    os_key = "WIN" if "windows" in asset else "LIN" if "linux" in asset else "MAC"
    replacements[os_key + ("X" if "x86" in asset else "A")] = sha
for name in ("install.ps1", "install.sh"):
    content = Path(__file__).with_name(name + ".in").read_text(encoding="utf-8")
    for k, v in replacements.items():
        content = content.replace("@" + k + "@", v)
    assert not re.search("@[A-Z]+@", content)
    (OUT / name).write_bytes(content.encode())
(OUT / "SHA256SUMS").write_text("".join(f"{digest(p)}  {p.name}\n" for p in sorted(OUT.iterdir())
        if p.name in ("cogbot-engine.zip", "install.ps1", "install.sh")), encoding="ascii")
print((OUT / "SHA256SUMS").read_text())
print("v" + VERSION)
