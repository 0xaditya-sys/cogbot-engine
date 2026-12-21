"""User-owned, declarative prompt extensions. No project plugin discovery or code execution."""
import json
from pathlib import Path
import re
from . import sessions


def commands(opts):
    path = Path.home() / ".cogbot" / "commands.json"
    if not path.is_file():
        return {}
    if path.is_symlink() or path.stat().st_size > 65536:
        raise ValueError("Use a regular commands.json under 64 KiB.")
    data = json.loads(path.read_text(encoding="utf8"))
    if not isinstance(data, dict) or len(data) > 48:
        raise ValueError("Expected up to 48 named commands.")
    for name, entry in data.items():
        if (not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", name)
                or not isinstance(entry, dict) or set(entry) != {"mode", "prompt"}
                or entry["mode"] not in ("code", "plan", "review", "auto", "parallel")
                or not isinstance(entry["prompt"], str) or not 0 < len(entry["prompt"].strip()) <= 4000
                or sessions.sensitive(entry, opts)):
            raise ValueError("Invalid or sensitive command in ~/.cogbot/commands.json")
    return data


def invoke(session, arg):
    from . import jobs
    name, _, value = arg.partition(" ")
    entry = commands(session.opts).get(name)
    if not entry:
        raise ValueError("Choose a name from /commands.")
    template = entry["prompt"]
    prompt = (template.replace("{{input}}", value) if "{{input}}" in template else template+" "+value).strip()
    mode = entry["mode"]
    if mode in ("auto", "parallel"):
        session.opts.mode = "code"
        jobs.handle(session, "/"+mode, prompt)
    else:
        session.opts.mode = mode
        session.ask(prompt)
