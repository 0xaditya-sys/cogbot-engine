"""Installed Cogbot entry point and one-shot commands."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

from . import __version__, engine, settings, manage, onboarding
from .credentials import Keys
from .shell import Session
from .usage import Usage
from .changes import Changes
from .runner import IMAGE
from .streaming import Display
from .tools import Tools
from .workspace import Workspace, safe_display


def main(argv=None):
    saved_provider, saved_model, saved_port = settings.load()
    parser = argparse.ArgumentParser(prog="cogbot", description="Start an interactive project session, or run a single task.")
    parser.add_argument("--version", action="version", version=f"Cogbot {__version__}")
    parser.add_argument("mode", nargs="?", choices=["web", "desktop", "tui", "acp", "serve", "tunnel", "draft", "pr-review", "check", "plan", "review", "code", "providers",
                    "setup", "doctor", "version", "update", "rollback", "uninstall"])
    parser.add_argument("task", nargs="?")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--listen-port", type=int, default=0, help="Dashboard or API localhost port (default: automatic)")
    parser.add_argument("--background", action="store_true", help="Detach the local API server after startup.")
    parser.add_argument("--persist-sessions", action="store_true", help="Save API history and proposals in the local profile.")
    parser.add_argument("--concurrent", type=int, choices=range(1, 5), default=1, help="Parallel API turns across sessions.")
    parser.add_argument("--check", action="append", default=[], help="Additional Docker verification command (repeatable, before --test).")
    parser.add_argument("--allow-apply", action="store_true", help="Permit approved API proposals to be applied.")
    parser.add_argument("--no-open", action="store_true", help="Print the web URL without launching a browser")
    parser.add_argument("--provider", choices=engine.PROVIDERS, default=os.getenv("COGBOT_PROVIDER", saved_provider))
    parser.add_argument("--model", default=os.getenv("COGBOT_MODEL"))
    parser.add_argument("--port", type=int, help="Override local server port on 127.0.0.1")
    parser.add_argument("--no-stream", action="store_true", help="Print complete answers only.")
    parser.add_argument("--resume", nargs="?", const="latest", metavar="ID", help="Reopen a project chat.")
    parser.add_argument("--no-save", action="store_true", help="Disable Cogbot session storage for this run.")
    parser.add_argument("--sandbox", choices=["docker", "host"], default="docker")
    parser.add_argument("--image", default=IMAGE, help="Installed Linux Docker image with sh and tar.")
    parser.add_argument("--plain", action="store_true", help="Use simple line-based input and output.")
    parser.add_argument("--access", choices=("files", "ask"), help="Limit model tools to files or allow approved actions.")
    parser.add_argument("--publish", action="store_true", help="Publish a verified draft PR or advisory review.")
    parser.add_argument("--agent", help="Named project or personal agent profile.")
    parser.add_argument("--steps", type=int, default=18)
    parser.add_argument("--test-timeout", type=int, default=300, help="Seconds per verification command.")
    parser.add_argument("--task-minutes", type=int, default=120)
    parser.add_argument("--rounds", type=int, default=4, help="Verification rounds per attempt, 1-12.")
    parser.add_argument("--context-chars", type=int, default=4800, help="Project evidence budget.")
    parser.add_argument("--review-model", default="", help="Independent review model on this provider.")
    runtime = parser.add_mutually_exclusive_group()
    runtime.add_argument("--runtime", choices=["full", "portable"], default="full",
                         type=lambda name: "full" if name == "hermes" else name)
    runtime.add_argument("--lite", action="store_const", dest="runtime", const="portable",
                         help="Use the portable runtime without project memory.")
    parser.add_argument("--test", nargs=argparse.REMAINDER, help="Last option. Test executable followed by arguments.")
    parser.add_argument("--include-untracked", action="store_true", help="Also read untracked, non-ignored files in Git projects.")
    parser.add_argument("--yes", action="store_true", help="Confirm uninstall without a prompt.")
    opts = parser.parse_args(argv)
    if opts.persist_sessions and opts.no_save:
        parser.error("--persist-sessions conflicts with --no-save.")
    if opts.mode != "serve" and (opts.concurrent != 1 or opts.persist_sessions):
        parser.error("Session server options require serve.")
    if opts.check and (not opts.test or opts.sandbox != "docker"):
        parser.error("--check requires Docker and --test.")
    if opts.runtime == "full":
        opts.runtime = "hermes"
    if opts.publish and opts.mode not in ("draft", "pr-review"):
        parser.error("--publish requires draft or pr-review.")
    if opts.mode != "serve" and (opts.background or opts.allow_apply):
        parser.error("--background and --allow-apply require serve.")
    if opts.mode == "tunnel":
        from .remote import tunnel
        return tunnel(opts.task, opts.listen_port)
    opts.access = opts.access or onboarding.access()
    if opts.mode in ("version", "update", "rollback", "uninstall"):
        if opts.task:
            parser.error("Unexpected argument.")
        if opts.mode == "version":
            print(f"Cogbot {__version__}")
        elif not manage.managed():
            parser.error("Use the GitHub Releases installer for managed commands.")
        elif opts.mode == "uninstall":
            manage.uninstall(opts.yes)
        elif opts.mode == "rollback":
            manage.rollback()
        else:
            manage.update()
        return 0
    if opts.plain:
        os.environ["COGBOT_PLAIN"] = "1"
    from . import project
    try:
        project.options(opts)
    except ValueError as exc:
        parser.error(str(exc))
    opts.keys = Keys()
    opts.usage = Usage(opts)
    if opts.provider not in engine.PROVIDERS or opts.runtime not in ("hermes", "portable"):
        parser.error("Check provider and runtime settings.")
    if opts.provider == saved_provider:
        if opts.model is None:
            opts.model = saved_model
        if opts.port is None:
            opts.port = saved_port
    if opts.agent:
        from .agents import select
        select(opts, Workspace(opts.repo, opts.include_untracked).root, opts.agent)
    if opts.model and not settings.valid_id(opts.model):
        parser.error("Invalid model ID.")
    if not 1 <= opts.steps <= 100:
        parser.error("--steps must be between 1 and 100.")
    if opts.resume and (opts.mode not in (None, "web", "desktop", "tui") or opts.no_save):
        parser.error("--resume requires interactive mode with session storage.")
    if opts.mode in ("draft", "pr-review"):
        from .forge import run
        return run(opts)
    if opts.mode == "serve":
        if opts.task or opts.test in ([], ["auto"]) or opts.sandbox != "docker" or not 0 <= opts.listen_port <= 65535:
            parser.error("Use serve with --repo PATH, optional --listen-port and an explicit Docker test command.")
        from .service import serve
        return serve(opts)
    if opts.mode in ("tui", "acp"):
        if opts.task or opts.test == []:
            parser.error("Use a project folder and an optional nonempty test command.")
        client, opts.mode = opts.mode, "code"
        if client == "acp":
            from .acp import serve
            return serve(opts)
        from .tui import run as full_screen
        return full_screen(opts)
    if opts.mode in ("web", "desktop"):
        from .dashboard_server import serve
        if opts.task or opts.test == [] or not 0 <= opts.listen_port <= 65535:
            parser.error("Use --repo PATH, a valid listen port and a nonempty test command.")
        desktop = opts.mode == "desktop"
        opts.mode, opts.access = "code", "files"
        return serve(opts, desktop)
    if opts.mode == "setup":
        onboarding.setup(opts)
        return 0
    if opts.mode == "doctor":
        return onboarding.doctor(opts)
    if opts.mode is None:
        if sys.stdin.isatty() and sys.stdout.isatty():
            manage.notification()
            if not opts.model and not opts.resume:
                onboarding.setup(opts)
        if opts.test == []:
            parser.error("--test needs an executable.")
        opts.mode = "code"
        return Session(opts).run()
    if opts.mode == "providers":
        settings.show_providers(opts.keys)
        return 0
    if opts.test is not None and (opts.mode != "code" or not opts.test):
        parser.error("--test requires code mode and a command.")
    work = Workspace(opts.repo, opts.include_untracked)
    print(safe_display(f"Cogbot {__version__} · {opts.mode} · {work.root}"), file=sys.stderr)
    print(f"{len(work.base)} text files · {work.skipped} excluded", file=sys.stderr)
    if opts.mode == "check":
        print(safe_display("\n".join(work.alerts) or "No warnings from local heuristic checks."))
        return int(bool(work.alerts))
    if not opts.task or not opts.model:
        parser.error("Provide a task and select a model via /settings or --model.")
    work.sandbox, work.image = opts.sandbox, opts.image
    work.test_timeout = opts.test_timeout
    if opts.test == ["auto"]:
        opts.test = project.command(work)
    tools = Tools(work, opts.mode, opts.test)
    run = engine.hermes if opts.runtime == "hermes" else engine.portable
    print(safe_display(f"{'full' if opts.runtime == 'hermes' else opts.runtime} · {opts.provider} · {opts.model}"), file=sys.stderr)
    output = Display()
    opts.emit = None if opts.no_stream else output
    answer = run(tools, opts, opts.task)
    output.finish(answer)
    print(opts.usage.compact(), file=sys.stderr)
    if tools.test_results:
        snapshot, result = tools.test_results[-1]
        print(f"Latest test: {result}" + (" (before further edits)" if snapshot != work.edits else ""))
    if opts.mode == "code" and not work.edits:
        print("No edits staged. No files written.", file=sys.stderr)
    if work.edits:
        print("\nProposed changes")
        print(safe_display("".join(work.diff())), end="")
        if sys.stdin.isatty() and sys.stdout.isatty() and input("\nType apply to write this diff, or Enter to discard: ") == "apply":
            print("Applied:", ", ".join(Changes(opts).apply(work)))
        else:
            print("Discarded. No files written.")
    return 0


def entry():
    try:
        if sys.argv[1:] in (["--task-worker"], ["--task-worker", "--lite"]):
            from .jobs import worker
            return worker()
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        sys.exit(130)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print("Cogbot:", safe_display(str(exc)), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    entry()
