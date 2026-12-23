"""Interactive coding session with reviewable edits and project checkpoints."""
import subprocess
import sys
import time

from . import __version__, engine, settings, sessions
from .streaming import Display
from .index import pending_impact
from . import ui, runner, changes, lsp, jobs, contracts
from .ui import paint, show_diff
from .review import Review
from .activity import Timeline
from .usage import Usage
from .providers import PROVIDERS, probe, valid_id
from .tools import Tools
from .workspace import Workspace, safe_display, SECRET

HELP = """
  /agents  /agent NAME      List or select a configured coding agent
  /workflow NAME TASK       Run a project workflow as one proposal
  /remote [login NAME|logout NAME]  Manage remote MCP connections
  /commands  /use NAME TEXT List or invoke personal workflow commands
  /settings                 Choose provider, API key, model and local port
  /providers                Show provider and key status
  /key [provider]           Enter or replace a key at a hidden prompt
  /forget [provider]        Delete session and Windows vault key
  /models [filter]          List and select a model from the active provider
  /model [provider] ID      Switch and remember the selection
  /ping                     Try one short model call without project data
  /plan  /code  /review     Change mode, optionally followed by a task
  /profile                  Show this project's Cogbot profile
  /remember NOTE            Store a project convention for future sessions
  /memory [remove TEXT]     Read notes or remove a unique matching note
  /skills [NAME]            List or view reusable skills
  /mcp [connect|disconnect]  Manage trusted tools for this project
  /map                      Show central files and parser coverage
  /find DESCRIPTION         Search local concepts and related code
  /trace [PATH:]SYMBOL      Follow calls and callers up to three hops
  /impact [PATH]            Inspect dependencies or review pending edits
  /context TASK             Preview automatic source selection offline
  /detect                   Inspect frameworks, dependencies and available suites
  /index [query]            Show indexed files and symbols
  /sessions  /resume [id]   List or reopen saved sessions in this project
  /history TEXT             Search messages in the last 100 saved sessions
  /fork                     Branch this chat and its pending edits
  /new  /delete-session ID  Start fresh or delete a saved checkpoint
  /issue [--verify] URL     Preview a public issue and propose a local fix
  /auto TASK                Plan, implement, check and repair a proposal
  /parallel TASK            Edit independent files concurrently, then verify together
  /background TASK          Start a detached task (optional --parallel before TASK)
  /tasks  /task ID          List tasks or inspect requirements and evidence
  /cancel ID  /continue ID  Stop or resume from a completed turn
  /collect ID               Bring a proposal into this session for review
  /delete-task ID           Remove a stopped task and its saved proposal
  /solve TASK               Implement, verify and repair in Docker
  /ci  /fix-ci              Inspect PR checks or propose a tested repair
  /fix [1-5]                Run tests, repair and retest in Docker
  /sandbox                  Show command isolation and image
  /git                      Inspect the current branch and files
  /branch [name]            List branches or create and switch
  /switch NAME              Switch to a local branch
  /commit MESSAGE           Commit only the latest applied batch
  /recover                  Roll back an interrupted apply after review
  /move OLD NEW  /delete PATH  Stage a file move or removal
  /checkpoints  /undo       Inspect or undo the latest apply
  /lsp                      Configure a trusted language server
  /usage  /rates            Inspect tokens, context and USD estimates
  /check                    Run local checks without a model
  /hunks                    Number changes for partial review
  /keep IDS  /reject IDS    Keep only or drop listed hunks, separated by spaces
  /review-undo  /review-redo  Reverse a selection before applying
  /diff  /apply  /discard   Review, approve or drop pending edits
  /status  /refresh         Inspect the session or refresh project files
  /clear  /exit             Clear chat or leave Cogbot

  End a line with a backslash for multi-line input. Ctrl+C cancels a turn.
  Never type a key into chat. Use /key with only a provider name.
"""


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
        opts.usage = Usage(opts)
        self.timeline = opts.timeline = Timeline(opts)
        self.review = Review()
        self.changes = changes.Changes(opts)
        self.branch = ""
        opts.history = []
        self.session_id = self.parent_id = None
        self.messages = []
        self.saved = False
        self.work = None
        self.loaded = False

    def reset(self):
        self.review.reset()
        self.timeline.clear()
        self.opts.history = []
        self.messages = []
        self.session_id = self.parent_id = None
        self.saved = False

    def checkpoint(self):
        self.saved = False
        if getattr(self.opts, "no_save", False) or not self.messages:
            return
        try:
            self.session_id = sessions.save(self.work, self.opts, self.session_id, self.messages, parent=self.parent_id)
            self.saved = True
        except (OSError, ValueError, RuntimeError) as exc:
            print("Session not saved. " + safe_display(str(exc)), file=sys.stderr)

    def fork(self):
        if getattr(self.opts, "no_save", False) or not self.messages or not self.saved:
            raise ValueError("Save a conversation first. Forking requires local session storage.")
        parent = self.session_id
        key = sessions.save(self.work, self.opts, None, self.messages, parent=parent)
        self.parent_id, self.session_id = parent, key
        self.review.reset()
        self.timeline.clear()
        return key

    def resume(self, key):
        previous, loaded = self.work, self.loaded
        if previous and previous.edits:
            if not self.saved or not self.session_id:
                raise ValueError("Review or save the current edits before switching.")
            saved = sessions.load(previous, self.session_id)
            if (saved["messages"] != self.messages or saved["pending"] != {
                    p: [sessions.digest(previous.base.get(p)), v] for p, v in previous.edits.items()}):
                raise ValueError("Session changed. Review the current edits before switching.")
        try:
            self.work = None
            self.refresh(force=True)
            key, mode, messages, parent = sessions.restore(self.work, self.opts, key, with_parent=True)
        except BaseException:
            self.work, self.loaded = previous, loaded
            raise
        self.review.reset()
        self.timeline.clear()
        self.parent_id = parent
        self.session_id, self.messages, self.saved = key, messages, True
        self.opts.history = messages.copy()
        if self.opts.runtime == "portable":
            self.trim_history()
        self.opts.mode = mode
        print(f"Resumed {key} · {len(messages)//2} turns · {len(self.work.edits)} pending files")
        print(safe_display(messages[-1]["content"][-1200:]))
        if self.work.edits:
            show_diff(self.work)

    def trim_history(self):
        history = self.opts.history
        while len(history) > 16 or sum(len(m["content"]) for m in history) > 32000:
            del history[:2]

    def refresh(self, force=False):
        if self.work and self.work.edits:
            raise ValueError("Use /apply or /discard first.")
        self.work = Workspace(self.opts.repo, self.opts.include_untracked,
                              previous=None if force else self.work)
        self.work.sandbox = getattr(self.opts, "sandbox", "docker")
        self.work.image = getattr(self.opts, "image", runner.IMAGE)
        if not getattr(self.opts, "no_save", False):
            from .native import profile
            self.work._index.catalog.folder = profile(self.work.root) / "index"
        self.work.test_timeout = getattr(self.opts, "test_timeout", 300)
        if self.opts.test == ["auto"]:
            from .project import command
            self.opts.test = command(self.work)
        self.loaded = True

    def status(self):
        opts = self.opts
        self.branch = changes.branch(self.work)
        if ui.interactive():
            print()
            print("\n".join(ui.header(self, ui.width())))
            print(paint(ui.fit(f"{len(self.work.base):,} files   ·   {self.work.skipped:,} excluded   ·   "
                               + ("memory only" if getattr(opts, "no_save", False) else "local autosave"), ui.width()), ui.MUTED))
            if opts.history or self.work.edits:
                print(ui.footer(self))
            if opts.model and PROVIDERS[opts.provider][1]:
                print(paint("  Hosted model · project context can leave this device", ui.GOLD))
            return
        scope = "folder" if not self.work.git else "Git + untracked" if opts.include_untracked else "Git tracked"
        print(paint(f"Cogbot  {__version__}", "1;36") + f"    {'full' if opts.runtime == 'hermes' else opts.runtime}  /  {opts.mode}")
        print("  Project  " + safe_display(str(self.work.root)))
        print(f"  Context  {scope} · {len(self.work.base)} text files · {self.work.skipped} excluded")
        print("  Model    " + safe_display(f"{opts.provider} / {opts.model or 'choose with /settings'}"))
        if opts.model and PROVIDERS[opts.provider][1]:
            print("  Hosted   Prompts and tool results can leave this machine.")
        if getattr(opts, "no_save", False):
            print("  Local session saving off")
        else:
            print("  Local sessions on · /sessions · --no-save to opt out")
        if opts.history or self.work.edits:
            key = self.session_id or "unsaved"
            print(f"  Session  {key} · {len(opts.history)} messages · {len(self.work.edits)} pending files")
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
        repairing = getattr(opts, "repairing", False)
        tools = Tools(self.work, opts.mode, None if repairing else opts.test,
                      None if repairing else getattr(opts, "lsp", None))
        tools.timeline = self.timeline
        if repairing or getattr(opts, "issue", False):
            tools.guard_tests = tuple(opts.test or ("<no-command>",))
            tools.restrict()
        output = getattr(opts, "display", None) or Display()
        opts.emit = None if getattr(opts, "no_stream", False) else output
        start = time.monotonic()
        print(paint(f"  {opts.provider} / {opts.model}  ·  Ctrl+C to cancel", "2"), flush=True)
        try:
            run = engine.hermes if opts.runtime == "hermes" and not getattr(opts, "media", None) else engine.portable
            answer = run(tools, opts, task)
        except (Exception, KeyboardInterrupt):
            self.work.edits = before
            raise
        output.finish(answer)
        pair = [{"role": "user", "content": task}, {"role": "assistant", "content": answer}]
        if getattr(opts, "display", None) or not getattr(opts, "no_save", False):
            self.messages = (self.messages + pair)[-64:]
            self.checkpoint()
        if opts.runtime == "portable" or getattr(opts, "media", None):
            opts.history.extend(pair)
            self.trim_history()
        if getattr(opts, "display", None):
            return
        if tools.test_results:
            snapshot, result = tools.test_results[-1]
            print(f"  Test {result}" + (" (before further edits)" if snapshot != self.work.edits else ""))
        if opts.mode == "code" and before == self.work.edits:
            print(paint("  No new edits staged this turn.", ui.MUTED))
        if before != self.work.edits and self.work.edits:
            print()
            show_diff(self.work)
        print(paint(ui.fit(f"  {time.monotonic()-start:.1f}s  ·  " + ui.footer(self), ui.width()), ui.MUTED))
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
            if self.work.edits and self.saved:
                print(f"Pending proposals saved locally. Resume with cogbot --resume {self.session_id}")
                return True
            if self.work.edits and input("Discard pending changes and exit? [y/N] ").lower() not in ("yes", "y"):
                return
            return True
        if cmd in ("/settings", "/model", "/models", "/key", "/forget") and self.work.edits:
            raise ValueError("Review pending edits with /apply or /discard before changing connections.")
        if cmd in ("/sessions", "/resume", "/delete-session", "/history", "/fork") and getattr(opts, "no_save", False):
            raise ValueError("Session storage disabled by --no-save.")
        if cmd in ("/agents", "/agent", "/workflow", "/remote"):
            from . import agents
            if cmd == "/agents":
                config = agents.config(self.work.root, opts)
                for section in ("agents", "skills", "workflows", "plugins", "remotes"):
                    print(section, ", ".join(sorted(config.get(section, {}))) or "none")
            elif cmd == "/agent":
                if self.work.edits:
                    raise ValueError("Resolve the proposal before switching agents.")
                agents.select(opts, self.work.root, arg)
                self.reset()
                print("Active agent", arg)
            elif cmd == "/workflow":
                print(safe_display(agents.workflow(self, arg)))
                if self.work.edits:
                    show_diff(self.work)
            else:
                from .remote import manage
                print(manage(opts, arg))
        elif cmd in ("/commands", "/use"):
            from . import extensions
            if cmd == "/commands":
                commands = extensions.commands(opts)
                if not commands:
                    print("Define workflows in ~/.cogbot/commands.json")
                for name, entry in commands.items():
                    print(name, entry["mode"])
            else:
                extensions.invoke(self, arg)
        elif cmd == "/issue":
            from . import issues
            issues.handle(self, arg)
        elif cmd in ("/ci", "/fix-ci"):
            from . import pull_requests
            if cmd == "/fix-ci":
                pull_requests.repair(self)
            else:
                result = pull_requests.inspect(self.work)
                print(safe_display(f"{result['repo']} #{result['number']} " + result["sha"]))
                for check in result["checks"]:
                    print(safe_display(check["status"] + "  " + check["name"]))
        elif cmd in jobs.COMMANDS:
            jobs.handle(self, cmd, arg)
        elif cmd == "/solve":
            runner.repair(self, "3", task=arg)
        elif cmd == "/fix":
            runner.repair(self, arg)
        elif cmd == "/sandbox":
            print(runner.describe(self.work, opts.test or ["no predefined test"]))
        elif cmd == "/lsp":
            lsp.command(self, arg)
        elif cmd in ("/git", "/branch", "/switch", "/commit", "/undo", "/recover", "/checkpoints"):
            changes.command(self, cmd, arg)
        elif cmd == "/usage":
            print(safe_display(opts.usage.report()))
        elif cmd == "/rates":
            print(safe_display(opts.usage.configure(arg)))
        elif cmd == "/fork":
            print("New thread", self.fork(), "from", self.parent_id)
        elif cmd == "/history":
            hits = sessions.search(self.work, self.opts, arg)
            print(safe_display("\n".join(f"{m['id']}   {m['role']}   {m['snippet']}" for m in hits)
                               or "No matches in recent sessions."))
        elif cmd == "/sessions":
            print(safe_display(sessions.listing(self.work)))
        elif cmd == "/resume":
            self.resume(arg or "latest")
        elif cmd == "/new":
            if self.work.edits and not self.saved:
                raise ValueError("Use /apply or /discard first.")
            self.work.edits.clear()
            self.reset()
            self.loaded = False
            print("New conversation. Use /sessions to reopen a saved chat.")
        elif cmd == "/delete-session":
            target = sessions.path(self.work, arg)
            if not target.is_file():
                raise ValueError("Unknown session.")
            if input("Type delete to remove this checkpoint > ") == "delete":
                target.unlink()
                if arg == self.session_id:
                    self.reset()
                print("Checkpoint deleted.")
        elif cmd in ("/map", "/find", "/trace"):
            if not arg and cmd != "/map":
                raise ValueError("Use /find DESCRIPTION or /trace [PATH:]SYMBOL.")
            if not self.work.edits:
                self.refresh()
            index = self.work.index()
            if cmd == "/map":
                answer = index.overview()
            elif cmd == "/find":
                answer = index.find(arg)
            else:
                answer = index.calls().trace(arg)
            print(safe_display(answer or "No matches."))
        elif cmd in ("/impact", "/context"):
            if cmd == "/context" and not arg:
                raise ValueError("Supply a task for /context.")
            if not self.work.edits:
                self.refresh()
            if cmd == "/impact":
                print(safe_display(self.work.index().dependencies().describe(arg) if arg else pending_impact(self.work)))
                if not arg:
                    for issue in contracts.findings(self.work):
                        print(safe_display("Check  " + issue))
            else:
                from .focus import snippets
                from .index import context
                print(safe_display(snippets(self.work, arg) or context(self.work, arg) or "No matches."))
        elif cmd in ("/move", "/delete"):
            if self.opts.mode != "code":
                raise ValueError("Use code mode for file changes.")
            from .refactor import move
            import shlex
            path, destination = shlex.split(arg) if cmd == "/move" else (arg, "")
            print(move(self.work, path, destination))
            self.checkpoint()
            ui.show_diff(self.work)
        elif cmd == "/detect":
            from .project import analyze
            import pprint
            print(safe_display(pprint.pformat(analyze(self.work.base))))
        elif cmd == "/index":
            if not self.work.edits:
                self.refresh()
            index = self.work.index()
            print(f"{len(index.rows)} files · {index.symbol_count} symbols · {self.work.reused} files reused · {index.catalog.hits} cached parses · {index.catalog.vector_hits} cached vectors")
            print(safe_display(index.search(arg) or "No matches."))
        elif cmd == "/help":
            ui.help_panel(HELP)
        elif cmd == "/settings" or (cmd == "/model" and not arg):
            choose(opts, *settings.configure(opts))
            if not opts.history:
                self.reset()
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
            self.reset()
        elif cmd == "/models":
            choose(opts, opts.provider, settings.choose_model(opts.provider, opts.port, opts.keys, arg), opts.port)
            if not opts.history:
                self.reset()
        elif cmd == "/model":
            provider, sep, model = arg.partition(" ")
            if not sep:
                provider, model = opts.provider, arg
            choose(opts, provider, model.strip(), opts.port if provider == opts.provider else None)
            if not opts.history:
                self.reset()
        elif cmd == "/ping":
            if not opts.model:
                raise ValueError("Select a model with /settings.")
            start = time.monotonic()
            probe(opts.provider, opts.port, opts.model, opts.keys, opts.usage)
            print(f"Connected to {opts.provider} / {opts.model} in {time.monotonic()-start:.1f}s.")
        elif cmd in ("/plan", "/review", "/code"):
            opts.mode = cmd[1:]
            if arg:
                self.ask(arg)
        elif cmd == "/hunks":
            self.review.show(self.work)
        elif cmd in ("/keep", "/reject", "/review-undo", "/review-redo"):
            action = cmd.removeprefix("/").removeprefix("review-")
            if action in ("undo", "redo") and arg:
                raise ValueError("Review history commands take no arguments.")
            self.review.change(self.work, action, [int(n) for n in arg.split()], cli=True)
            self.checkpoint()
            show_diff(self.work)
            print("Review updated in memory. Recheck the remaining proposal before /apply.")
        elif cmd == "/diff":
            show_diff(self.work)
            if self.work.edits:
                print("  /impact to check callers outside this proposal")
        elif cmd == "/apply":
            show_diff(self.work)
            if self.work.edits and input("Type apply to save the displayed changes > ") == "apply":
                print("Applied:", ", ".join(self.changes.apply(self.work)))
                self.review.reset()
                self.timeline.clear()
                self.loaded = True
                self.checkpoint()
        elif cmd == "/discard":
            if self.session_id:
                sessions.path(self.work, self.session_id).unlink(missing_ok=True)
            self.work.edits.clear()
            self.reset()
            self.loaded = False
            print("Pending edits and chat cleared.")
        elif cmd == "/refresh":
            self.refresh(force=True)
            self.status()
        elif cmd == "/clear":
            if self.session_id:
                sessions.path(self.work, self.session_id).unlink(missing_ok=True)
            self.reset()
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
        if getattr(self.opts, "resume", None):
            self.resume(self.opts.resume)
        else:
            self.refresh()
        self.status()
        composer = ui.Composer(self, HELP)
        if composer.editor:
            print(paint(ui.fit("/ commands    Ctrl+G mode    Alt+Enter newline    Ctrl+D exit", ui.width()), ui.MUTED))
        else:
            print("  /settings for models and keys · /help for commands · /exit to leave")
        while True:
            try:
                line = composer.read()
                while line.endswith("\\"):
                    line = line[:-1] + "\n" + input("     … ")
                # Windows PowerShell may prefix the first pipeline record with a UTF-8 BOM.
                line = line.lstrip("\ufeff").strip()
                if line and self.handle(line):
                    return 0
            except EOFError:
                print("\nSession closed." + (" Checkpoint saved." if self.saved else " Unsaved proposals discarded."))
                return 0
            except KeyboardInterrupt:
                print("\nCancelled. Use /exit to quit.")
            except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
                print(paint(safe_display(str(exc)), "33"))
