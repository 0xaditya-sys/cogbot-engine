"""Dispatch the installed zipapp without importing anything from the target project."""
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile


def dispatch():
    with zipfile.ZipFile(sys.argv[0]) as archive:
        runtime = json.loads(archive.read("runtime.json"))
    args = sys.argv[1:]
    options = args[:args.index("--test")] if "--test" in args else args
    lite = "--lite" in options or "--runtime=portable" in options or any(
        pair == ("--runtime", "portable") for pair in zip(options, options[1:]))
    if not lite and not set(options).intersection({"--version", "--help", "-h"}):
        if not runtime:
            sys.exit("Hermes was not installed. Reinstall from a full checkout or run cogbot --lite.")
        root, python = map(Path, runtime)
        if not (root / "run_agent.py").is_file() or not python.is_file():
            sys.exit("Hermes checkout or environment moved. Run the installer again or use --lite.")
        if os.path.normcase(sys.executable) != os.path.normcase(str(python)):
            cmd = [str(python), "-I", "-X", "utf8", os.path.abspath(sys.argv[0]), *args]
            if os.name != "nt":
                os.execv(cmd[0], cmd)
            # Windows delivers Ctrl+C to the entire console process group.
            with subprocess.Popen(cmd) as proc:
                while True:
                    try:
                        sys.exit(proc.wait())
                    except KeyboardInterrupt:
                        continue
        sys.path.insert(1, str(root))
    from .__main__ import entry
    entry()
