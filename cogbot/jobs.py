"""Project-scoped task checkpoints. The worker never writes to the project."""
from contextlib import contextmanager
from copy import copy
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

from . import autonomy, changes, runner, sessions, ui, project
from .credentials import Keys
from .isolation import isolated
from .focus import check_python
from .providers import PROVIDERS
from .syntax import check_syntax
from .usage import Usage
from .workspace import Workspace, safe_display

COMMANDS = {"/auto", "/parallel", "/background", "/tasks", "/task", "/collect", "/continue", "/cancel", "/delete-task"}
FINISHED = {"ready", "needs-review", "untested", "cancelled", "paused"}


def directory(work):
    base = sessions.folder(work)
    return base.parent.parent / "tasks" / base.name


def path(work, key):
    if not sessions.ID.fullmatch(key):
        raise ValueError("Use the 12-character ID from /tasks.")
    return directory(work) / (key + ".json")


@contextmanager
def exclusive(target):
    # The OS releases the lock on worker death. Never replace the lock inode.
    with target.with_suffix(".lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError("Task is running. Use /task or /cancel.") from None
        yield


def snapshot(work):
    return [changes.revision(work), sessions.digest(json.dumps(
        {p: sessions.digest(v) for p, v in work.base.items()}, sort_keys=True))]


def settings(work, opts):
    values = [*sessions.connection(opts), opts.runtime, work.sandbox, work.image,
              sessions.digest(json.dumps(opts.test or []))]
    if getattr(opts, "policy", None):
        values.append(sessions.digest(json.dumps(opts.policy, sort_keys=True)))
    return values


def save(target, state, opts):
    if sessions.sensitive(state, opts):
        raise ValueError("Sensitive task blocked. Redact credentials first.")
    data = json.dumps(state, ensure_ascii=False).encode()
    if len(data) > sessions.LIMIT:
        raise ValueError("Task exceeds the 4 MiB checkpoint limit.")
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_bytes(data)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def load(target):
    if target.is_symlink() or not target.is_file() or target.stat().st_size > sessions.LIMIT:
        raise ValueError("Missing or oversized task.")
    try:
        state = json.loads(target.read_text(encoding="utf-8"))
        if (state["project"] == target.parent.name and state["id"] == target.stem
                and state["version"] == 1 and isinstance(state["edits"], dict)
                and state["requirements"] == autonomy.requirements(state["goal"])
                and isinstance(state["plan"], list) and len(state["plan"]) <= autonomy.MAX_STEPS
                and 0 <= state["cursor"] <= len(state["plan"])
                and all(k in state for k in ("status", "review", "test", "issues", "settings", "snapshot"))):
            return state
    except (TypeError, KeyError, ValueError, RecursionError):
        pass
    raise ValueError("Invalid task checkpoint.")


def restore(work, opts, state):
    if work.edits:
        raise ValueError("Use /apply or /discard first.")
    if state["settings"] != settings(work, opts) or state.get("options", project.options(opts)) != project.options(opts):
        raise ValueError("Reopen with the same model, runtime, project scope, image and test command.")
    if state["snapshot"] != snapshot(work):
        raise ValueError("Project or Git revision changed. Start a fresh task.")
    if sessions.sensitive(state, opts):
        raise ValueError("Sensitive checkpoint blocked.")
    try:
        for name, new in state["edits"].items():
            if (new is not None and not isinstance(new, str)) or (name in work.base and runner.protected(name, opts.test or ())):
                raise ValueError("Invalid or protected task output.")
            if new is None:
                work.remove(name)
                continue
            old = work.base.get(name, "")
            work.edit(name, old, new, whole=True)
            check_python(name, old, new)
            check_syntax(name, old, new)
    except BaseException:
        work.edits.clear()
        raise


def describe(state, brief=False):
    key = state["id"]
    line = f"{key}  {state['status']}  {state['cursor']}/{len(state['plan'])} steps  {len(state['edits'])} files"
    if brief:
        return line + "  " + " ".join(state["goal"].split())[:64]
    rows = [line, state["goal"], f"Verification rounds  {state.get('checks', 0)}"]
    if "baseline" in state:
        rows.append(f"Baseline exit {state['baseline']['code']} · {state.get('suite_runs', 0)} checks · "
                    f"{len(state.get('replans', []))} replans · reviewer {state.get('reviewer','default')}")
        for trial in state.get("verification", [])[-8:]:
            rows.append(f"  {trial['phase']} · exit {trial['code']} · new failures {trial['new']}")
    if state.get("restored_step"):
        rows.append("Restored and retested an earlier step after a regression.")
    if state.get("stalled"):
        rows.append(state["stalled"])
    if state.get("events"):
        rows.append("Recent tool calls")
        for event in state["events"][-12:]:
            rows.append(f"  {event['name']} · {event['status']} · {event.get('elapsed', 0)}s")
    if state.get("isolation"):
        rows.append("Isolation  " + state["isolation"])
    if state.get("serial_retry"):
        rows.append("Parallel merge rejected. Retried in dependency order.")
    if state.get("parallel"):
        rows.append(f"Parallel groups merged  {state.get('waves', [])}")
    for item in state.get("rounds", []):
        result = "untested" if item["test"] is None else f"test exit {item['test']}"
        rows.append(f"  {item['proposal']}  {result}  {item['issues']} findings  "
                    f"{len(item['supported'])}/{len(state['requirements'])} cited  " + ", ".join(item["files"]))
    for i, step in enumerate(state["plan"]):
        marker = "done" if i < state["cursor"] else "next" if i == state["cursor"] else "todo"
        rows.append(f"  {marker}  {step['action']}  {' '.join(step['files'])}\n        Check {step['check']}")
    for i, text in enumerate(state["requirements"], 1):
        assessment = next((row for row in state["review"] if row["id"] == i), None)
        status = "pending" if not assessment else "supported" if assessment["met"] else "unresolved"
        if status == "supported" and state["test"] not in (None, 0):
            status = "cited, tests failed"
        rows.append(f"  {i}  {status}  {text}")
        if assessment:
            rows.append("     " + assessment["reason"])
            if assessment["met"]:
                rows.append(f"     {assessment['path']}  {assessment['evidence']}")
    rows.extend(state["issues"])
    rows.append("Tests not run." if state["test"] is None else f"Docker test exit {state['test']}.")
    if state.get("error"):
        rows.append(state["error"])
    return "\n".join(rows)


def run(work, opts, target, state):
    cancel = target.with_suffix(".cancel")
    start = time.monotonic()

    def stop():
        if cancel.exists() or time.monotonic() - start > project.options(opts)["task_minutes"] * 60:
            raise KeyboardInterrupt

    from .activity import Timeline
    opts = copy(opts)
    if not getattr(opts, "timeline", None):
        opts.timeline = Timeline(opts)
    previous_events = state.get("events", [])
    first = opts.timeline.serial
    reviewed = None

    def persist():
        nonlocal reviewed
        # Do not replace a verified checkpoint with an unreviewed repair, even
        # when the best proposal so far still has unresolved test failures.
        record = state
        if state["status"] == "repairing":
            reviewed = {k: state[k] for k in ("edits", "issues", "test", "review")}
        if reviewed and state["status"] in {"checking", "reviewing"}:
            record = dict(state, **reviewed)
        if record["status"] != "implementing":
            record.pop("workers", None)
        if hasattr(opts, "usage"):
            record["usage"] = opts.usage.report()
        # Detached progress records retain tool names and timings only.
        events = [{k: v for k, v in row.items() if k in ("name", "start", "status", "elapsed")}
                  for row in opts.timeline.snapshot() if row["id"] > first]
        if events:
            record["events"] = (previous_events + events)[-40:]
        save(target, record, opts)
        print(safe_display(describe(record, True)), flush=True)

    restore(work, opts, state)
    work.test_timeout = project.options(opts)["test_timeout"]
    try:
        state.pop("error", None)
        with isolated(work) as task:
            state["isolation"] = "detached worktree" if task.root != work.root else "snapshot"
            autonomy.execute(task, opts, state, persist, stop)
    except (Exception, KeyboardInterrupt) as exc:
        # Resume from the last complete turn. Never serialize errors containing prompts or keys.
        last = load(target)
        last.update(status="cancelled" if isinstance(exc, KeyboardInterrupt) else "paused",
                    error="Stopped at a checkpoint." if isinstance(exc, KeyboardInterrupt) else
                    f"Worker stopped ({type(exc).__name__}). Check model, project and test settings before /continue.")
        if isinstance(exc, subprocess.TimeoutExpired):
            last["error"] = "Command timed out. Inspect test duration. For a larger timeout start a new task."
        elif isinstance(exc, ValueError) and str(exc).startswith(("Docker could not run", "Docker is required")):
            last["error"] = "Check that Docker is running and the selected Linux image contains the executable and dependencies. Then continue."
        last.pop("workers", None)
        save(target, last, opts)
        if isinstance(exc, KeyboardInterrupt):
            return
        raise


def launch(work, opts, target):
    # Pass only the chosen in-memory key through an anonymous pipe. No key in argv or task JSON.
    args = {k: getattr(opts, k) for k in ("model", "port", "provider", "runtime", "include_untracked", "test", "steps")}
    args.update(project.options(opts), agent=getattr(opts, "agent", None))
    args.update(repo=str(work.root), image=work.image, key=opts.keys.session.get(opts.provider),
                task_id=target.stem, checkpoint=sessions.digest(target.read_text(encoding="utf-8")))
    entry = Path(sys.argv[0]).resolve()
    if entry.suffix != ".pyz":
        entry = Path(__file__).resolve().with_name("start.py")
    cmd = [sys.executable, "-I", "-X", "utf8", str(entry), "--task-worker"]
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--task-worker"]
    if opts.runtime == "portable":
        cmd.append("--lite")
    flags = (dict(creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
             if os.name == "nt" else dict(start_new_session=True))
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, **flags)
    with proc.stdin:
        proc.stdin.write(json.dumps(args).encode())


def worker():
    opts = SimpleNamespace(**json.loads(sys.stdin.buffer.read(65536)))
    opts.keys = Keys()
    if opts.key:
        opts.keys.set(opts.provider, opts.key)
    del opts.key
    opts.usage = Usage(opts)
    work = Workspace(opts.repo, opts.include_untracked)
    work.image = opts.image
    from .native import profile
    work._index.catalog.folder = profile(work.root) / "index"
    if getattr(opts, "agent", None):
        from .agents import select
        select(opts, work.root, opts.agent)
    target = path(work, opts.task_id)
    with exclusive(target):
        if sessions.digest(target.read_text(encoding="utf-8")) != opts.checkpoint:
            raise ValueError("Task has already been resumed.")
        try:
            run(work, opts, target, load(target))
        except Exception:
            state = load(target)
            if state["status"] == "queued":
                state.update(status="paused", error="Project changed before the worker started. Check /task.")
                save(target, state, opts)
            raise


def collect(session, state):
    if state["status"] not in FINISHED or not state["edits"]:
        raise ValueError("No completed proposal to collect. Use /task to inspect progress.")
    session.refresh(force=True)
    restore(session.work, session.opts, state)
    if session.opts.test and state.get("options") is not None:
        session.work.verification = dict(
            goal=state["goal"], snapshot=state["snapshot"], settings=settings(session.work, session.opts),
            options=state["options"], accepted=(sessions.digest(json.dumps(state["edits"], sort_keys=True))
            if state["status"] == "ready" and state["test"] == 0 else None))
    summary = describe(state)
    session.messages = (session.messages + [dict(role="user", content=state["goal"]),
                                             dict(role="assistant", content=summary)])[-64:]
    session.opts.history = session.messages.copy()
    session.checkpoint()
    if not getattr(session.opts, "display", None):
        ui.show_diff(session.work)
    print("Pending human review. Use /impact, /apply or /discard.")


def handle(session, cmd, arg, *, detached=False, expected_head=None):
    opts, work = session.opts, session.work
    if getattr(opts, "no_save", False):
        raise ValueError("Durable tasks are disabled by --no-save.")
    if cmd == "/tasks":
        files = sorted(directory(work).glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not files:
            print("No tasks in this project.")
        for target in files[:30]:
            try:
                print(safe_display(describe(load(target), True)))
            except (ValueError, OSError):
                print(safe_display(target.stem + "  unreadable"))
        return
    fresh = cmd in ("/auto", "/parallel", "/background")
    target = path(work, secrets.token_hex(6) if fresh else arg)
    if not fresh:
        state = load(target)
        if cmd == "/task":
            print(safe_display(describe(state)))
            return
        if cmd == "/cancel":
            if state["status"] not in FINISHED:
                target.with_suffix(".cancel").touch()
                print("Cancellation requested after the current model or test call.")
            else:
                print("Task has already stopped.")
            return
        if cmd == "/delete-task":
            with exclusive(target):
                if input("Type delete to remove this task and its proposal > ") == "delete":
                    target.unlink()
                    target.with_suffix(".cancel").unlink(missing_ok=True)
            return
    if opts.mode != "code" or not opts.model or work.edits:
        raise ValueError("Use code mode with a selected model and no pending edits.")
    if cmd == "/collect":
        with exclusive(target):
            state = load(target)
            print(safe_display(describe(state)))
            collect(session, state)
        return
    if work.sandbox != "docker":
        raise ValueError("Autonomous tasks require the default Docker sandbox. Host tests are disabled.")
    session.refresh(force=True)
    work = copy(session.work)
    work.edits = {}
    if fresh:
        concurrent = cmd == "/parallel" or (cmd == "/background" and arg.startswith("--parallel "))
        if cmd == "/background" and concurrent:
            arg = arg[len("--parallel "):].strip()
        state = dict(options=project.options(opts), reproduce=bool(expected_head), parallel=concurrent, project=target.parent.name, id=target.stem, version=1, status="queued", goal=arg,
                     requirements=autonomy.requirements(arg), settings=settings(work, opts), snapshot=snapshot(work),
                     plan=[], cursor=0, review=[], test=None, issues=[], edits={})
    state.setdefault("options", project.options(opts))
    if expected_head and (state["snapshot"][0][-1] != expected_head or
                          changes.git(work, "status", "--porcelain")):
        raise ValueError("Local revision no longer matches the PR.")
    if sessions.sensitive([state, opts.test or []], opts):
        raise ValueError("Possible credential in task or command.")
    if opts.test or PROVIDERS[opts.provider][1] or state.get("parallel"):
        concurrency = ("Up to three concurrent file editors using the portable provider loop. "
                       if state.get("parallel") else "")
        details = runner.describe(work, opts.test) if opts.test else "No test command configured."
        budget = project.options(opts)
        rounds = budget["rounds"]
        extra = budget.get("check", [])
        if extra:
            details += "\nAdditional isolated checks " + ascii(extra)
        runs = 1 + (2 + len(extra)) * rounds + autonomy.MAX_STEPS
        reviewer = budget["review_model"] or opts.model
        runner.authorize(f"{concurrency}{details}\n{opts.provider} / {opts.model} · review {reviewer} · "
                         f"up to {autonomy.MAX_STEPS * 2 + rounds * 4 + 1} model turns of {min(opts.steps,12)} steps, "
                         f"{budget['task_minutes']} min checked between calls. Baseline, intermediate, "
                         f"affected Python, Node or Go tests and full checks · at most {runs} Docker runs "
                         f"({budget['test_timeout']}s each). Selected source and test feedback go to these models. "
                         "Model usage may cost money. No automatic apply.", "auto")
    if fresh:
        save(target, state, opts)
    print(f"Task {target.stem} · /task {target.stem} for details", flush=True)
    if cmd == "/background" or (cmd == "/continue" and detached):
        if not fresh:
            with exclusive(target):
                # Holding the OS lock proves no active worker owns this checkpoint.
                # Changing its nonce invalidates a delayed queued worker's input.
                if state != load(target):
                    raise ValueError("Task changed or is already running.")
                restore(work, opts, state)
                target.with_suffix(".cancel").unlink(missing_ok=True)
                state.update(status="queued", attempt=secrets.token_hex(8))
                save(target, state, opts)
        try:
            launch(work, opts, target)
        except OSError:
            with exclusive(target):
                if state == load(target):
                    state.update(status="paused", error="Worker could not start.")
                    save(target, state, opts)
            raise
        print(f"Use /collect {target.stem} when finished.")
        return
    with exclusive(target):
        target.with_suffix(".cancel").unlink(missing_ok=True)
        run(work, opts, target, load(target))
        result = load(target)
        print(safe_display(describe(result)))
        if result["edits"] and result["status"] != "cancelled":
            collect(session, result)
