"""Exercise the actual alternate screen, prompt and view switching via a PTY."""
import os
from pathlib import Path
import sys
import tempfile
import pexpect

with tempfile.TemporaryDirectory() as d:
    Path(d,"app.py").write_text("print('example')\n")
    p = pexpect.spawn(sys.executable, ["-I","cogbot/start.py","tui","--lite","--repo",d,
                      "--model","test","--no-save"],timeout=10,encoding="utf8",dimensions=(30,110),
                      env=dict(os.environ, TERM="xterm-256color", PROMPT_TOOLKIT_NO_CPR="1"))
    try:
        p.expect("Ready")
        p.sendline("/map")
        p.expect("app.py")
        p.send("\x1bOR")
        p.expect("No calls")
        p.send("\x1bOS")
        p.expect("No pending")
        p.send("\x1bOQ")
        p.expect("app.py")
        p.send("\x11")
        p.expect(pexpect.EOF)
        print("Full screen command, timeline, diff, chat and quit passed.")
    finally:
        p.close(force=True)
