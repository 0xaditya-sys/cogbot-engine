"""Personal installation. Run with py -3 -I cogbot/install.py from a checkout."""
import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import zipfile


def add_windows_path(folder):
    import ctypes
    import winreg
    from ctypes import wintypes as win
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, "Environment", 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
        try:
            path, kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            path, kind = "", winreg.REG_EXPAND_SZ
        if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
            raise ValueError("Unexpected registry value for user Path.")
        existing = {os.path.normcase(os.path.expandvars(p.strip('"')).rstrip("\\"))
                    for p in path.split(";")}
        if os.path.normcase(str(folder)) in existing:
            return
        value = path.rstrip(";") + (";" if path else "") + str(folder)
        winreg.SetValueEx(key, "Path", 0, kind, value)
    send = ctypes.WinDLL("user32").SendMessageTimeoutW
    send.argtypes = [win.HWND, win.UINT, win.WPARAM, win.LPCWSTR, win.UINT, win.UINT, ctypes.c_void_p]
    send(0xffff, 0x001a, 0, "Environment", 2, 2000, None)


def provision(root, home):
    required = ["run_agent.py", "uv.lock", "pm/lock.json", "agent/agent_init.py", "tools/registry.py"]
    if not all((root / file).is_file() for file in required):
        sys.exit("Full Cogbot source required. In a sparse clone run git sparse-checkout disable, "
                 "then rerun install.py. For portable only use install.py --lite.")
    digest = hashlib.sha256((root / "uv.lock").read_bytes()).hexdigest()[:16]
    env_dir = home / "runtimes" / digest
    python = env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    uv = shutil.which("uv")
    if not uv:
        # Only bootstrap the package manager. Model dependencies come from the frozen lock.
        version = json.loads((root / "pm/lock.json").read_text(encoding="utf-8"))["packages"]["uv"]["version"]
        dest = home / "installer" / version
        uv = dest / "bin" / ("uv.exe" if os.name == "nt" else "uv")
        if not uv.exists():
            subprocess.run([sys.executable, "-I", "-m", "pip", "install", "--disable-pip-version-check",
                            "--target", str(dest), "--only-binary=:all:", "uv==" + version], check=True)
        if not uv.exists():
            uv = next(dest.rglob(uv.name), None)
        if not uv:
            sys.exit("Install uv, then run this installer again.")
    print("Preparing the locked Cogbot environment (Python 3.14) ...", flush=True)
    env = dict(os.environ, UV_PROJECT_ENVIRONMENT=str(env_dir), UV_PYTHON_DOWNLOADS="automatic")
    for key in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "UV_PROJECT"):
        env.pop(key, None)
    subprocess.run([str(uv), "--quiet", "sync", "--frozen", "--python", "3.14", "--no-install-project",
                    "--extra", "anthropic", "--extra", "mcp"], cwd=root, env=env, check=True, capture_output=True)
    with tempfile.TemporaryDirectory() as profile:
        env["HERMES_HOME"] = profile
        subprocess.run([str(python), "-I", "-c",
                        "import sys;sys.path.insert(0,sys.argv[1]);from run_agent import AIAgent;"
                        "import tools.schemas, anthropic, mcp, browser_harness", str(root)],
                       cwd=root, env=env, check=True, capture_output=True)
    subprocess.run([str(python), "-I", str(root / "cogbot/provision.py"), str(uv)],
                   cwd=root, env=env, check=True, capture_output=True)
    return [str(root), str(python)]


def install():
    if sys.version_info < (3, 11):
        sys.exit("Install Python 3.11 or newer first.")
    parser = argparse.ArgumentParser()
    parser.add_argument("--lite", action="store_true", help="Install only the offline-capable portable launcher.")
    args = parser.parse_args()
    source = Path(__file__).resolve().parent
    windows = os.name == "nt"
    home = Path.home() / ".cogbot"
    folder = home / "bin" if windows else Path.home() / ".local" / "bin"
    archive = home / "cogbot.pyz"
    command = folder / ("cogbot.cmd" if windows else "cogbot")
    for dest in (home, folder):
        dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    if command.is_symlink() or (command.exists() and b"Cogbot launcher" not in command.read_bytes()[:100]):
        sys.exit(f"Refusing to replace another command at {command}")
    runtime = None if args.lite else provision(source.parent, home)
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        package = Path(tmp) / "cogbot.pyz"
        with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("__main__.py", "from cogbot.bootstrap import dispatch\ndispatch()\n")
            bundle.writestr("runtime.json", json.dumps(runtime))
            for path in sorted(source.glob("*.py")):
                if path.name != "install.py":
                    bundle.write(path, "cogbot/" + path.name)
            for path in sorted((source / "dashboard").glob("*")):
                if path.suffix in {".html", ".js", ".css", ".svg"}:
                    bundle.write(path, "cogbot/dashboard/" + path.name)
            license_path = source.parent / "LICENSE"
            if license_path.is_file():
                bundle.write(license_path, "LICENSE")
        subprocess.run([sys.executable, "-I", str(package), "--version"], check=True)
        os.replace(package, archive)
    if windows:
        python = sys.executable.replace("%", "%%")
        launcher = f'@echo off\nrem Cogbot launcher\n"{python}" -I -X utf8 "%~dp0..\\cogbot.pyz" %*\n'
    else:
        launcher = ('#!/bin/sh\n# Cogbot launcher\nexec ' + shlex.quote(sys.executable)
                    + ' -I ' + shlex.quote(str(archive)) + ' "$@"\n')
    with tempfile.NamedTemporaryFile("w", dir=folder, encoding="utf-8", delete=False) as fp:
        fp.write(launcher)
    os.chmod(fp.name, 0o700)
    os.replace(fp.name, command)
    if windows:
        add_windows_path(folder)
        print("Installed for your user. For this PowerShell window run:")
        print(r'$env:Path = "$HOME\.cogbot\bin;$env:Path"')
    else:
        print('Installed. If needed, add this to your shell profile:')
        print('export PATH="$HOME/.local/bin:$PATH"')
    print("Run cogbot in a project and type /settings." if runtime else "Run cogbot --lite in a project.")


if __name__ == "__main__":
    install()
