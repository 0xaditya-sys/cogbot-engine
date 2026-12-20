"""Source launcher and entry point for the packaged Python engine."""
from pathlib import Path
import sys

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cogbot.__main__ import entry


if __name__ == "__main__":
    if len(sys.argv) == 1 and not getattr(sys, "frozen", False):
        from cogbot.desktop import command
        import subprocess
        sys.exit(subprocess.call(command()))
    entry()
