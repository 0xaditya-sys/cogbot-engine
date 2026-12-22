"""Start from an isolated interpreter. Never import from the user's project."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cogbot.__main__ import entry

if sys.argv[1:] == ["--verify-runtime"]:
    from run_agent import AIAgent
    from bots.roster_probe import NO_REPLY_MARKER
    import anthropic
    import browser_harness
    import mcp
    import prompt_toolkit
    import tools.schemas
    print("Full Cogbot runtime ready.")
else:
    entry()
