"""Versioned per-user installation. All release operations retain user settings."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

from . import __version__

WIN = os.name == "nt"
REPO = "0xaditya-sys/cogbot-engine"
API = "https://api.github.com/repos/" + REPO + "/releases/latest"
RELEASES = "https://github.com/" + REPO + "/releases/download/"
BUNDLE = "cogbot-engine.zip"
OWNER = "cogbot-managed-v1"
UV = "uv.exe" if WIN else "uv"
PROFILE = '\n# Cogbot managed PATH\nexport PATH="$HOME/.local/bin:$PATH"\n# End Cogbot managed PATH\n'


def root():
    if WIN:
        return Path(os.environ["LOCALAPPDATA"]) / "Cogbot" / "managed"
    return Path.home() / ".local/share/cogbot/managed"


def launcher():
    if WIN:
        return Path.home() / ".cogbot/bin/cogbot.cmd"
    return Path.home() / ".local/bin/cogbot"


def atomic(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        out.write(data)
    try:
        temp.chmod(0o700)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def slot_path(slot):
    if not isinstance(slot, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+-[0-9a-f]{12}", slot):
        raise ValueError("Invalid installation version.")
    return root() / "versions" / slot


def python(folder):
    return folder / (".venv/Scripts/python.exe" if WIN else ".venv/bin/python")


def state():
    path = root() / "state.json"
    if path.is_symlink() or root().is_symlink() or not path.is_file():
        raise ValueError("Use the GitHub Releases installer for managed commands.")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("owner") != OWNER:
        raise ValueError("Unrecognized installation.")
    slot_path(data["current"])
    return data


def managed():
    return Path(__file__).resolve().parent.parent.parent == root().resolve() / "versions"


def windows_path(folder, remove=False):
    import winreg
    from .install import add_windows_path
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, "Environment", 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
        try:
            value, kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            value, kind = "", winreg.REG_EXPAND_SZ
        keep = [p for p in value.split(";") if os.path.normcase(os.path.expandvars(p.strip('"')).rstrip("\\"))
                != os.path.normcase(str(folder))]
        if remove:
            winreg.SetValueEx(key, "Path", 0, kind, ";".join(keep))
        elif len(keep) == len(value.split(";")):
            add_windows_path(folder)
            return True
    return False


def path_setup():
    if WIN:
        return windows_path(launcher().parent)
    shell = Path(os.getenv("SHELL", "")).name
    file = Path.home() / (".zshrc" if shell == "zsh" else ".bashrc" if shell == "bash" else ".profile")
    if str(launcher().parent) in os.environ.get("PATH", "").split(os.pathsep):
        return False
    if not file.exists() or PROFILE not in file.read_text(encoding="utf-8"):
        with file.open("a", encoding="utf-8") as stream:
            stream.write(PROFILE)
        return file.name
    return False


def shell_bytes(folder):
    exe, script = python(folder), folder / "cogbot/start.py"
    if WIN:
        # cmd.exe resumes a replaced batch file at its old byte offset. Keep
        # the end of the invocation fixed across version lengths. Use the slot
        # once so old launchers with two absolute paths land in whitespace.
        slot = str(folder).replace("%", "%%")
        invocation = (f'set "COGBOT_SLOT={slot}"\r\n'
                      r'"%COGBOT_SLOT%\.venv\Scripts\python.exe" -I -X utf8 "%COGBOT_SLOT%\cogbot\start.py" %*')
        legacy = f'"{exe}" -I -X utf8 "{script}"'.replace("%", "%%") + " %*"
        # Match the v0.10.0 cursor even if a user rolls back twice.
        width = len(legacy.encode()) + 2 * (len("0.10.0-000000000000") - len(folder.name))
        # Run cleanup in the invoking shell after the locked interpreter exits.
        # The one-use marker is issued only by a confirmed uninstall.
        base = str(root()).replace("%", "%%")
        return ("\r\n".join([
            "@echo off", "rem Cogbot launcher managed", "setlocal DisableDelayedExpansion",
            'set "COGBOT_REMOVE_ID=%RANDOM%-%RANDOM%-%RANDOM%"',
            invocation + " " * (width - len(invocation.encode())), "if not %ERRORLEVEL%==0 exit /b %ERRORLEVEL%",
            rf'if not exist "{base}\remove-%COGBOT_REMOVE_ID%" exit /b 0',
            rf'rmdir /s /q "{base}"',
            rf'if exist "{base}" exit /b 1',
            # cmd.exe can reopen its own batch file even when processing exit /b.
            # Only defer the launcher unlink. Runtime removal above is synchronous.
            'set "COGBOT_CMD=%~f0"', f'set "COGBOT_MANAGED={base}"',
            (r'start "" /b "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" '
             '-NoProfile -NonInteractive -Command "Start-Sleep -Seconds 2; '
             '$p=$env:COGBOT_CMD; if (!(Test-Path -LiteralPath $env:COGBOT_MANAGED) -and '
             '([IO.File]::ReadAllText($p).Contains(' + "'rem Cogbot launcher managed'" + '))) '
             '{Remove-Item -LiteralPath $p -Force}"'),
            'exit /b %ERRORLEVEL%', "",
        ])).encode()
    return ('#!/bin/sh\n# Cogbot launcher managed\nexec ' + shlex.join(
        [str(exe), "-I", "-X", "utf8", str(script)]) + ' "$@"\n').encode()


def verify(folder):
    with tempfile.TemporaryDirectory() as temp:
        env = dict(os.environ, HERMES_HOME=temp)
        subprocess.run([str(python(folder)), "-I", "-X", "utf8", str(folder / "cogbot/start.py"),
                        "--verify-runtime"], env=env, cwd=folder, timeout=150, check=True, capture_output=True)


def activate(current, previous, path_added):
    target = launcher()
    if target.is_symlink() or (target.exists() and b"Cogbot launcher" not in target.read_bytes()[:120]):
        raise ValueError(f"Refusing to replace another program at {target}")
    data = dict(owner=OWNER, current=current, previous=previous, path_added=path_added)
    old = target.read_bytes() if target.exists() else None
    atomic(target, shell_bytes(slot_path(current)))
    try:
        atomic(root() / "state.json", json.dumps(data).encode())
    except BaseException:
        if old is None:
            target.unlink(missing_ok=True)
        else:
            atomic(target, old)
        raise


def install(bundle, uv):
    digest = hashlib.file_digest if hasattr(hashlib, "file_digest") else None
    with bundle.open("rb") as stream:
        sha = digest(stream, "sha256").hexdigest() if digest else hashlib.sha256(stream.read()).hexdigest()
    version = __version__ + "-" + sha[:12]
    target = slot_path(version)
    base = root()
    if base.is_symlink() or (base / "versions").is_symlink():
        raise ValueError("Refusing linked installation directories.")
    base.mkdir(mode=0o700, exist_ok=True, parents=True)
    old = state() if (base / "state.json").exists() else {}
    if not old and any(p.name != "python" for p in base.iterdir()):
        raise ValueError("Unrecognized files at the managed installation path.")
    print("Cogbot " + __version__ + "   3/3   Verifying the full Cogbot runtime", flush=True)
    if not target.exists():
        target.mkdir(parents=True, mode=0o700)
        try:
            with zipfile.ZipFile(bundle) as archive:
                archive.extractall(target)
            runtime = target / UV
            shutil.copy2(uv, runtime)
            runtime.chmod(0o700)
            env = {k: v for k, v in os.environ.items() if not k.startswith(("UV_", "PYTHON")) and k != "VIRTUAL_ENV"}
            env.update(UV_PYTHON_INSTALL_DIR=str(base / "python"), UV_PROJECT_ENVIRONMENT=str(target / ".venv"))
            subprocess.run([str(runtime), "sync", "--managed-python", "--python", "3.14", "--frozen",
                            "--no-install-project", "--extra", "anthropic", "--extra", "mcp"],
                           cwd=target, env=env, check=True, capture_output=True)
            subprocess.run([str(python(target)), "-I", str(target / "cogbot/provision.py"), str(runtime)],
                           cwd=target, env=env, check=True, capture_output=True)
            verify(target)
        except BaseException:
            shutil.rmtree(target, ignore_errors=True)
            if not old:
                try:
                    target.parent.rmdir()
                except OSError:
                    pass
            raise
    else:
        verify(target)
    prior = old.get("current")
    if prior == version:
        prior = old.get("previous")
    if not old and launcher().is_file() and b"Cogbot launcher" in launcher().read_bytes()[:120]:
        atomic(base / "legacy", launcher().read_bytes())
        prior = "legacy"
    added = old.get("path_added") if old else path_setup()
    activate(version, prior, added)
    print("Ready. Open a project and type cogbot. Use cogbot doctor to check your setup.")


def bootstrap():
    if len(sys.argv) != 2:
        sys.exit("Run the installer from the Cogbot GitHub release.")
    try:
        install(Path(sys.argv[0]).resolve(), Path(sys.argv[1]).resolve())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit("Installation failed. " + str(exc))


def versions(tag):
    if not isinstance(tag, str) or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("Expected a stable release tag.")
    return tuple(map(int, tag[1:].split(".")))


def fetch(url, limit, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "Cogbot-release-client"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        if not response.geturl().startswith("https://"):
            raise ValueError("Release redirects must use HTTPS.")
        data = response.read(limit+1)
        if len(data) > limit:
            raise ValueError("Unexpected release file size.")
        return data


def latest(timeout=10):
    release = json.loads(fetch(API, 1_000_000, timeout))
    if release.get("draft") or release.get("prerelease"):
        raise ValueError("A stable release is required.")
    versions(release["tag_name"])
    return release


def notification():
    if not managed() or os.environ.get("COGBOT_NO_UPDATE_CHECK"):
        return
    cache = root() / "last-check"
    try:
        if cache.is_file() and time.time() - cache.stat().st_mtime < 86400:
            tag = cache.read_text(encoding="ascii")
        else:
            tag = latest(2)["tag_name"]
            atomic(cache, tag.encode("ascii"))
        if versions(tag) > versions("v" + __version__):
            print(f"Cogbot {tag} is available. Run cogbot update.")
    except (ValueError, OSError, KeyError, TypeError):
        pass


def verified_bundle(release):
    tag = release["tag_name"]
    versions(tag)
    asset = next((a for a in release["assets"] if a["name"] == BUNDLE), None)
    if not asset or not re.fullmatch(r"sha256:[0-9a-f]{64}", asset.get("digest") or ""):
        raise ValueError("Missing GitHub asset digest.")
    data = fetch(f"{RELEASES}{tag}/{BUNDLE}", 200_000_000, 180)
    if "sha256:" + hashlib.sha256(data).hexdigest() != asset["digest"]:
        raise ValueError("Release checksum mismatch.")
    return data


def update():
    active = state()
    release = latest()
    tag = release["tag_name"]
    if versions(tag) <= versions("v" + __version__):
        print("Cogbot is up to date.")
        return
    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp) / BUNDLE
        bundle.write_bytes(verified_bundle(release))
        subprocess.run([sys.executable, "-I", "-X", "utf8", str(bundle),
                        str(slot_path(active["current"]) / UV)], cwd=tmp, check=True)


def rollback():
    old = state()
    previous = old["previous"]
    if not previous:
        raise ValueError("No previous installation to restore.")
    if previous == "legacy":
        atomic(launcher(), (root() / "legacy").read_bytes())
        print("Restored the previous checkout launcher. Rerun the Releases installer to reactivate.")
        return
    verify(slot_path(previous))
    activate(previous, old["current"], old["path_added"])
    print("Activated " + previous.split("-")[0])


def uninstall(yes):
    data = state()
    if not yes and input("Remove Cogbot runtimes and launcher, keeping user data? Type uninstall > ") != "uninstall":
        print("Cancelled.")
        return
    target = launcher()
    if target.is_symlink() or target.read_bytes() != shell_bytes(slot_path(data["current"])):
        raise ValueError("Launcher changed. Refusing to remove another program.")
    if WIN:
        ticket = os.getenv("COGBOT_REMOVE_ID", "")
        if not re.fullmatch(r"[0-9]+-[0-9]+-[0-9]+", ticket):
            raise ValueError("Run uninstall from the installed cogbot command.")
        if Path.cwd().resolve().is_relative_to(root().resolve()):
            raise ValueError("Run uninstall from outside the managed directory.")
    if data["path_added"]:
        if WIN:
            windows_path(target.parent, remove=True)
        elif data["path_added"] in (".bashrc", ".zshrc", ".profile"):
            path = Path.home() / data["path_added"]
            if path.is_file():
                content = path.read_text(encoding="utf-8")
                if PROFILE in content:
                    path.write_text(content.replace(PROFILE, "", 1), encoding="utf-8")
    if WIN:
        atomic(root() / ("remove-" + ticket), b"confirmed")
        print("Removing managed installation.")
    else:
        target.unlink()
        shutil.rmtree(root())
        print("Launcher removed.")
    print("Retained preferences, credentials, project data and checkpoints.")
