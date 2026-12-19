"""One interactive session. Keep history and pending edits in memory."""
import os
import subprocess
import sys
import time

from . import __version__, engine, settings
from .providers import PROVIDERS, probe, valid_id
from .tools import Tools
from .workspace import Workspace, safe_display, SECRET

HELP = """
  /settings                 Choose provider, API key, model and local port
  /providers                Show provider and key status
  /key [provider]           Enter or replace a key at a hidden prompt
  /forget [provider]        Delete session and Windows vault key
  /models [filter]          List and select a model from the active provider
  /model [provider] ID      Switch and remember the selection
  /ping                     Try one short model call without project data
  /plan  /code  /review     Change mode, optionally followed by a task
  /profile                  Show this project's Hermes profile
  /remember NOTE            Store a project convention for future sessions
  /memory [remove TEXT]     Read notes or remove a unique matching note
  /skills [NAME]            List or view reusable skills
  /mcp [connect|disconnect] Manage trusted tools for this project
  /check                    Run local checks without a model
  /diff  /apply  /discard   Review, approve or drop pending edits
  /status  /refresh         Inspect the session or refresh project files
  /clear  /exit             Clear chat or leave Cogbot

  End a line with a backslash for multi-line input. Ctrl+C cancels a turn.
  Never type a key into chat. Use /key with only a provider name.
"""


def paint(text, code):
    if not sys.stdout.isatty() or "NO_COLOR" in os.environ or os.getenv("TERM") == "dumb":
        return text
    if os.name == "nt" and not (os.getenv("WT_SESSION") or os.getenv("TERM_PROGRAM")):
        return text
    return f"\033[{code}m{text}\033[0m"


def show_diff(work):
    if not work.edits:
        print("No pending changes.")
    for line in work.diff():
        code = "32" if line.startswith("+") else "31" if line.startswith("-") else "36" if line.startswith("@") else "0"
        print(paint(safe_display(line.rstrip("\n")), code))


def choose(opts, provider, model, port):
    if not model:
        print("Selection unchanged.")
        return
    if provider not in PROVIDERS or not valid_id(model) or SECRET.search(model):
        raise ValueError("Use /model PROVIDER MODEL_ID. For API keys use /key.")
    if any(value and value in model for value in opts.keys.session.values()):
        raise ValueError("A credential cannot be a model ID.")
    settings.save(provider, model, port)
    if (provider, model, port) != (opts.provider, opts.model, opts.port):
        opts.history.clear()
        print("Model changed. Prior chat cleared.")
    opts.provider, opts.model, opts.port = provider, model, port
    print(f"Selected {provider} / {model}. Use /ping to test.")
    if PROVIDERS[provider][1]:
        print("Hosted model. Prompts, selected project text and tool results may go to this provider.")


class Session:
    def __init__(self, opts):
        self.opts = opts
        opts.history = []
        self.work = None
        self.loaded = False

    def refresh(self):
        if self.work and self.work.edits:
            raise ValueError("Use /apply or /discard first.")
        self.work = Workspace(self.opts.repo, self.opts.include_untracked)
        self.loaded = True

    def status(self):
        opts = self.opts
        scope = "folder" if not self.work.git else "Git + untracked" if opts.include_untracked else "Git tracked"
        print(paint(f"Cogbot  {__version__}", "1;36") + f"    {opts.runtime}  /  {opts.mode}")
        print("  Project  " + safe_display(str(self.work.root)))
        print(f"  Context  {scope} · {len(self.work.base)} text files · {self.work.skipped} excluded")
        print("  Model    " + safe_display(f"{opts.provider} / {opts.model or 'choose with /settings'}"))
        if opts.model and PROVIDERS[opts.provider][1]:
            print("  Hosted   Prompts and tool results can leave this machine.")
        if opts.history or self.work.edits:
            print(f"  Session  {len(opts.history)} messages · {len(self.work.edits)} pending files")
        if self.work.git and not self.work.base and not opts.include_untracked:
            print("  No readable tracked files. Start with --include-untracked for new Git projects.")

    def ask(self, task):
        opts = self.opts
        if not opts.model:
            raise ValueError("Choose a provider and model with /settings first.")
        if SECRET.search(task) or any(v in task for v in opts.keys.session.values()):
            raise ValueError("Possible secret detected. Use /key for credentials or redact the prompt.")
        if not self.loaded and not self.work.edits:
            self.refresh()
        self.loaded = False
        before = self.work.edits.copy()
        tools = Tools(self.work, opts.mode, opts.test)
        start = time.monotonic()
        print(paint(f"  {opts.provider} / {opts.model}  ·  Ctrl+C to cancel", "2"), flush=True)
        try:
            run = engine.hermes if opts.runtime == "hermes" else engine.portable
            answer = run(tools, opts, task)
        except (Exception, KeyboardInterrupt):
            self.work.edits = before
            raise
        print("\n" + safe_display(answer))
        if opts.runtime == "portable":
            opts.history.extend([{"role": "user", "content": task}, {"role": "assistant", "content": answer}])
            while len(opts.history) > 16 or sum(len(m["content"]) for m in opts.history) > 32000:
                del opts.history[:2]
        if tools.test_results:
            snapshot, result = tools.test_results[-1]
            print(f"  Test {result}" + (" (before further edits)" if snapshot != self.work.edits else ""))
        if before != self.work.edits and self.work.edits:
            print()
            show_diff(self.work)
        print(paint(f"  {time.monotonic()-start:.1f}s · {len(self.work.edits)} pending files", "2"))
        if self.work.edits:
            print("  /diff to inspect · /apply to save · /discard to drop")

    def handle(self, line):
        opts = self.opts
        if not line.startswith("/"):
            self.ask(line)
            return
        cmd, _, arg = line.partition(" ")
        arg = arg.strip()
        if cmd in ("/exit", "/quit"):
            if self.work.edits and input("Discard pending changes and exit? [y/N] ").lower() not in ("yes", "y"):
                return
            return True
        if cmd in ("/settings", "/model", "/models", "/key") and self.work.edits:
            raise ValueError("Review pending edits with /apply or /discard before changing connections.")
        if cmd == "/help":
            print(HELP)
        elif cmd == "/settings" or (cmd == "/model" and not arg):
            choose(opts, *settings.configure(opts))
        elif cmd == "/providers":
            settings.show_providers(opts.keys)
        elif cmd in ("/key", "/forget"):
            provider = arg or opts.provider
            if provider not in PROVIDERS or not PROVIDERS[provider][1]:
                raise ValueError("Specify a hosted provider name only. See /providers.")
            if cmd == "/key":
                settings.key_prompt(opts.keys, provider)
            elif input(f"Remove stored {provider} key? [y/N] ").lower() in ("yes", "y"):
                opts.keys.forget(provider)
                print("Removed Cogbot keys. Environment variables are unchanged.")
            opts.history.clear()
        elif cmd == "/models":
            choose(opts, opts.provider, settings.choose_model(opts.provider, opts.port, opts.keys, arg), opts.port)
        elif cmd == "/model":
            provider, sep, model = arg.partition(" ")
            if not sep:
                provider, model = opts.provider, arg
            choose(opts, provider, model.strip(), opts.port if provider == opts.provider else None)
        elif cmd == "/ping":
            if not opts.model:
                raise ValueError("Select a model with /settings.")
            start = time.monotonic()
            probe(opts.provider, opts.port, opts.model, opts.keys)
            print(f"Connected to {opts.provider} / {opts.model} in {time.monotonic()-start:.1f}s.")
        elif cmd in ("/plan", "/review", "/code"):
            opts.mode = cmd[1:]
            if arg:
                self.ask(arg)
        elif cmd == "/diff":
            show_diff(self.work)
        elif cmd == "/apply":
            show_diff(self.work)
            if self.work.edits and input("Type apply to save the displayed changes > ") == "apply":
                print("Applied:", ", ".join(self.work.apply()))
                self.loaded = True
        elif cmd == "/discard":
            self.work.edits.clear()
            opts.history.clear()
            self.loaded = False
            print("Pending edits and chat cleared.")
        elif cmd == "/refresh":
            self.refresh()
            self.status()
        elif cmd == "/clear":
            opts.history.clear()
            print("Chat cleared. Pending edits are unchanged.")
        elif cmd == "/status":
            self.status()
        elif cmd in ("/profile", "/memory", "/remember", "/skills", "/mcp"):
            from .native import commands
            print(safe_display(commands(cmd, arg, self.work, opts)))
        elif cmd == "/check":
            if not self.work.edits:
                self.refresh()
            print(safe_display("\n".join(self.work.alerts) or "No local warnings on the original snapshot."))
        else:
            print("Unknown command. Use /help.")

    def run(self):
        self.refresh()
        self.status()
        print("  /settings for models and keys · /help for commands · /exit to leave")
        while True:
            try:
                line = input(paint(f"\n{self.opts.mode} > ", "1;36"))
                while line.endswith("\\"):
                    line = line[:-1] + "\n" + input("     … ")
                # Windows PowerShell may prefix the first pipeline record with a UTF-8 BOM.
                line = line.lstrip("\ufeff").strip()
                if line and self.handle(line):
                    return 0
            except EOFError:
                print("\nSession closed. Unsaved proposals discarded.")
                return 0
            except KeyboardInterrupt:
                print("\nCancelled. Use /exit to quit.")
            except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
                print(paint(safe_display(str(exc)), "33"))
