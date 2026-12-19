"""CLI for one local project and one task per invocation."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

from . import __version__, engine
from .tools import Tools
from .workspace import Workspace, safe_display


def main(argv=None):
    parser = argparse.ArgumentParser(prog="cogbot", description="Inspect a Git project or propose a reviewed patch.")
    parser.add_argument("--version", action="version", version=f"Cogbot {__version__}")
    parser.add_argument("mode", choices=["check", "plan", "review", "code", "providers"])
    parser.add_argument("task", nargs="?")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--provider", choices=engine.PROVIDERS, default=os.getenv("COGBOT_PROVIDER", "ollama"))
    parser.add_argument("--model", default=os.getenv("COGBOT_MODEL"))
    parser.add_argument("--port", type=int, help="Override local server port on 127.0.0.1")
    parser.add_argument("--steps", type=int, default=18)
    parser.add_argument("--runtime", choices=["hermes", "portable"], default="hermes")
    parser.add_argument("--test", nargs=argparse.REMAINDER, help="Last option. Test executable followed by arguments.")
    opts = parser.parse_args(argv)
    if opts.mode == "providers":
        for provider, (url, key) in engine.PROVIDERS.items():
            status = ("set" if os.getenv(key) else "missing") if key else "loopback"
            print(f"{provider:12} {key or url:36} {status}")
        return 0
    if opts.test is not None and (opts.mode != "code" or not opts.test):
        parser.error("--test requires code mode and a command.")
    work = Workspace(opts.repo)
    print(safe_display(f"Cogbot {__version__} · {opts.mode} · {work.root}"), file=sys.stderr)
    print(f"{len(work.base)} text files · {work.skipped} excluded", file=sys.stderr)
    if opts.mode == "check":
        print(safe_display("\n".join(work.alerts) or "No warnings from local heuristic checks."))
        return int(bool(work.alerts))
    if not opts.task or not opts.model or not 1 <= opts.steps <= 100:
        parser.error("Provide a task, --model or COGBOT_MODEL, and between 1 and 100 steps.")
    if opts.provider not in engine.PROVIDERS:
        parser.error("Invalid COGBOT_PROVIDER.")
    tools = Tools(work, opts.mode, opts.test)
    run = engine.hermes if opts.runtime == "hermes" else engine.portable
    print(safe_display(f"{opts.runtime} · {opts.provider} · {opts.model}"), file=sys.stderr)
    answer = run(tools, opts, opts.task)
    print(safe_display(answer))
    if tools.test_results:
        snapshot, result = tools.test_results[-1]
        print(f"Latest test: {result}" + (" (before further edits)" if snapshot != work.edits else ""))
    if work.edits:
        print("\nProposed changes")
        print(safe_display("".join(work.diff())), end="")
        if sys.stdin.isatty() and sys.stdout.isatty() and input("\nType apply to write this diff, or Enter to discard: ") == "apply":
            print("Applied:", ", ".join(work.apply()))
        else:
            print("Discarded. No files written.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        sys.exit(130)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print("Cogbot:", safe_display(str(exc)), file=sys.stderr)
        sys.exit(2)
