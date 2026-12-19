"""First-run configuration and diagnostics. Never log API keys."""
import importlib.util
import json
from pathlib import Path
import shutil
import sys

from . import manage, providers, settings, __version__
from .shell import choose
from .workspace import safe_display


def access():
    path = settings.preferences().with_name("permissions.json")
    if not path.exists():
        return "ask"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))["access"]
        if value in ("ask", "files"):
            return value
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return "files"


def setup(opts):
    print(f"\nCogbot {__version__}   /   Setup\n")
    print("1   Select a provider and model. Hosted providers receive your prompts and selected code.")
    selected = settings.configure(opts)
    if not selected[1]:
        print("Setup cancelled. Use /settings or cogbot setup to choose a model.")
        return
    print("\n2   Choose model tools. You review file changes before applying them.")
    print("    files   Search, read and propose edits")
    print("    ask     Also allow approved commands and configured integrations")
    value = input(f"Access [default {opts.access}] > ").lower().strip() or opts.access
    if value not in ("files", "ask"):
        raise ValueError("Choose files or ask.")
    opts.history = []
    choose(opts, *selected)
    opts.access = value
    manage.atomic(settings.preferences().with_name("permissions.json"), json.dumps({"access": value}).encode())
    if input("\n3   Send a short connection test? Provider charges may apply. [y/N] ").lower().strip() in ("y", "yes"):
        try:
            providers.probe(opts.provider, opts.port, opts.model, opts.keys, opts.usage)
            print("Connection test passed.")
        except (RuntimeError, OSError, ValueError) as exc:
            print(safe_display(f"Connection test failed. {exc} Try /settings and /ping."))
    print("Preferences saved. Start with cogbot inside any project.")


def doctor(opts):
    print(f"Cogbot {__version__}   /   Diagnostics (offline)")
    print("Install     ", "GitHub Releases" if manage.managed() else "source")
    print("Python      ", sys.version.split()[0])
    missing = [name for name in ("run_agent", "anthropic", "mcp", "browser_harness", "prompt_toolkit")
               if importlib.util.find_spec(name) is None]
    print("Hermes      ", "missing " + ", ".join(missing) if missing else "dependencies found")
    print("Project     ", safe_display(str(Path(opts.repo).resolve())))
    print("Tools       ", opts.access)
    for tool in ("git", "docker"):
        print(f"{tool:<12}", "on PATH" if shutil.which(tool) else "optional, unavailable")
    print("Model       ", safe_display(f"{opts.provider} / {opts.model or 'run cogbot setup'}"))
    try:
        key, source = opts.keys.get(opts.provider, providers.PROVIDERS[opts.provider][1])
        print("Credential  ", source if key else "missing, use /key or an environment variable")
    except RuntimeError:
        print("Credential   vault unavailable")
    print("To test the provider, start cogbot and run /ping.")
    return int(bool(missing) and opts.runtime == "hermes")
