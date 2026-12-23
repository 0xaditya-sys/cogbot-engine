"""Local v1 API. One repository and one model per process, with explicit review."""
import copy
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading

from . import __version__, autonomy, changes, contracts, engine, jobs, providers, sessions
from .activity import Timeline
from .changes import Changes
from .tools import Tools
from .usage import Usage
from .workspace import Workspace


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


@dataclass
class Session:
    id: str = field(default_factory=lambda: secrets.token_hex(16))
    revision: int = 0
    history: list = field(default_factory=list)
    proposal: dict | None = None
    work: Workspace | None = None
    snapshot: list | None = None
    head: list | None = None
    task: dict | None = None

    def view(self):
        return dict(id=self.id, revision=self.revision, proposal=self.proposal)

    def resolve(self, decision):
        if self.history:
            self.history[-1]["content"] += "\n[Cogbot: proposal " + decision + ".]"
        self.task = None
        self.proposal = self.work = self.snapshot = self.head = None
        self.revision += 1


class Service(ThreadingHTTPServer):
    # Wait for request handlers (especially apply) on orderly process exit.
    daemon_threads = False

    def __init__(self, opts):
        self.opts = copy.copy(opts)
        self.opts.repo = Path(opts.repo).resolve(strict=True)
        self.opts.runtime, self.opts.access = "portable", "files"
        self.workspace()
        self.token = secrets.token_urlsafe(32)
        self.sessions = {}
        self.gate = threading.Lock()
        self.state = threading.Lock()
        self.active = {}
        self.limit = getattr(opts, "concurrent", 1)
        self.folder = None
        self.lease = None
        self.stopping = False
        super().__init__(("127.0.0.1", opts.listen_port), Handler)
        self.host = "127.0.0.1:" + str(self.server_port)
        if getattr(opts, "persist_sessions", False) and not opts.no_save:
            try:
                self.folder = sessions.folder(self.workspace()) / "api" / self.identity()
                self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                lock = jobs.exclusive(self.folder / "server")
                lock.__enter__()
                self.lease = lock
                self.restore()
            except BaseException:
                self.server_close()
                raise

    def server_close(self):
        super().server_close()
        if self.lease:
            self.lease.__exit__(None, None, None)
            self.lease = None

    def identity(self):
        from .project import options
        return sessions.digest(json.dumps([jobs.settings(self.workspace(), self.opts),
                                           options(self.opts), self.opts.image], sort_keys=True))

    def save(self, s):
        if self.folder:
            data = dict(history=s.history, revision=s.revision, task=s.task, head=s.head,
                        snapshot=s.snapshot, edits=s.work.edits if s.work else {}, proposal=s.proposal)
            if s.task:
                data["edits"] = None
            if self.token in json.dumps(data):
                raise Problem(422, "Sensitive checkpoint withheld.")
            jobs.save(self.folder / (s.id + ".json"), data, self.opts)

    def restore(self):
        for path in sorted(self.folder.glob("*.json")):
            if not re.fullmatch("[0-9a-f]{32}", path.stem) or path.is_symlink():
                continue
            if path.stat().st_size > sessions.LIMIT or len(self.sessions) >= 8:
                raise ValueError("Unexpected API checkpoint size or count.")
            data = json.loads(path.read_text(encoding="utf-8"))
            if sessions.sensitive(data, self.opts):
                raise ValueError("Sensitive session checkpoint blocked.")
            edits = data.pop("edits")
            s = Session(id=path.stem, **data)
            if s.proposal:
                if s.task:
                    edits = s.task["edits"]
                work = self.workspace()
                if jobs.snapshot(work) == s.snapshot:
                    self.stage(work, edits)
                    s.work = work
                    s.proposal = self.proposal(work, s.task, restored=True)
                else:
                    s.proposal["status"] = "stale"
            self.sessions[s.id] = s

    @staticmethod
    def stage(work, edits):
        for name, value in edits.items():
            if value is None:
                work.remove(name)
            else:
                work.edit(name, work.base.get(name, ""), value, whole=True)

    @staticmethod
    def proposal(work, task, restored=False):
        status = "pending"
        if task:
            status = "verified" if not restored and task["status"] == "ready" else "needs-review"
        return dict(files=sorted(work.edits), deleted=sorted(
            p for p, value in work.edits.items() if value is None), status=status,
            diff="".join(work.diff()), findings=contracts.findings(work),
            blockers=task["issues"] if task else [], test=task["test"] if task else None)

    def workspace(self):
        work = Workspace(self.opts.repo, self.opts.include_untracked)
        if work.root != self.opts.repo:
            raise ValueError("Select the project root with --repo.")
        work.image = self.opts.image
        if not self.opts.no_save:
            work._index.catalog.folder = sessions.profile(work.root) / "index"
        return work

    def prompt(self, session, data, event):
        task, mode = data.get("text"), data.get("mode", "plan")
        resume = data.get("_resume")
        if resume:
            task = resume["goal"]
            mode = "parallel" if resume["parallel"] else "auto"
        if session.proposal and not resume:
            raise Problem(409, "Apply or discard the pending proposal first.")
        if mode not in ("plan", "review", "code", "auto", "parallel") or not isinstance(task, str) or not task.strip():
            raise Problem(400, "Provide text and a plan, review or code mode.")
        autonomous = mode in ("auto", "parallel")
        if autonomous and (not self.opts.test or len(task) > 8000):
            raise Problem(409, "Auto requires a server-side Docker test command and a goal under 8001 characters.")
        opts = copy.copy(self.opts)
        if not opts.model:
            raise Problem(409, "Restart with --model ID.")
        if autonomous and sessions.sensitive(getattr(opts, "check", []), opts):
            raise Problem(400, "Sensitive verification settings.")
        if len(task) > 100000 or sessions.sensitive(task, opts) or self.token in task:
            raise Problem(400, "Oversized or sensitive prompt.")
        opts.mode, opts.history, opts.usage = mode, list(session.history), Usage(opts)
        cancel = self.active[session.id][1]

        def check():
            if cancel.is_set():
                raise Problem(409, "Turn cancelled.")

        def activity(row):
            check()
            event("tool", dict(id=row["id"], name=row["name"] if row["name"] in tools.schemas else "unknown",
                               status=row["status"]))

        def progress(chunk):
            check()
            if chunk:
                event("progress", dict(characters=len(chunk)))

        try:
            event("start", dict(id=session.id, revision=session.revision, mode=mode))
            work = self.workspace()
            head = changes.revision(work)
            work.image = opts.image
            tools = Tools(work, "code" if autonomous else mode)
            tools.quiet = True
            tools.timeline = Timeline(opts, activity)
            opts.emit = None if opts.no_stream else progress
            check()
            snapshot = jobs.snapshot(work)
            state = None
            if resume:
                if snapshot != session.snapshot:
                    raise Problem(409, "Project changed. Start a fresh task.")
                self.stage(work, resume["edits"])

            recovery = None

            def checkpoint(task_state):
                nonlocal recovery
                if task_state["edits"] != work.edits or not work.edits:
                    return
                # While testing an experimental repair, preserve the previous reviewed candidate.
                if (recovery and recovery["status"] == "repairing"
                        and task_state["status"] in ("checking", "reviewing")):
                    return
                if sessions.sensitive(task_state, opts):
                    raise Problem(422, "Sensitive checkpoint withheld.")
                recovery = copy.deepcopy(task_state)
                if self.folder:
                    check()
                    self.save(Session(session.id, session.revision + 1, session.history,
                                      self.proposal(work, task_state, restored=True),
                                      work, snapshot, head, task_state))
            if autonomous:
                opts.timeline, opts.service = tools.timeline, True
                try:
                    state = autonomy.verified(work, opts, task, lambda row: event("phase", row), check,
                                              parallel=mode == "parallel", resume=resume,
                                              checkpoint=checkpoint, retain=True)
                except providers.Unavailable as exc:
                    if recovery is None:
                        raise
                    check()
                    self.stage(work, recovery["edits"])
                    reason = "Provider timed out." if isinstance(exc, providers.ProviderTimeout) else "Provider unavailable."
                    state = dict(recovery, status="paused", test=None, review=[],
                                 issues=[reason + " Retry from this checkpoint."])
                except ValueError:
                    raise Problem(422, "Autonomous verification failed. Prior session preserved.") from None
                answer = jobs.describe(dict(state, id=session.id))
            else:
                answer = engine.portable(tools, opts, task)
            check()
            proposal = None
            if work.edits:
                if mode != "code" and not autonomous:
                    raise Problem(403, "Read-only turn.")
                proposal = self.proposal(work, state)
            payload = [answer, proposal]
            if (sessions.sensitive(payload, opts) or sessions.sensitive(work.edits, opts)
                    or len(encoded := json.dumps(payload)) > 8_000_000 or self.token in encoded):
                raise Problem(422, "Sensitive or oversized result withheld.")
            history = opts.history + [dict(role="user", content=task), dict(role="assistant", content=answer)]
            while len(history) > 24 or sum(len(m["content"]) for m in history) > 60000:
                del history[:2]
            with self.state:
                check()
                updated = Session(session.id, session.revision + 1, history, proposal,
                                  work if proposal else None, snapshot, head, state)
                self.save(updated)
                self.sessions[session.id] = updated
            return dict(**updated.view(), answer=answer)
        except BaseException:
            # A normal cancellation restores the last committed session. A process
            # crash instead leaves the latest complete phase available on disk.
            self.save(session)
            raise

    def dispatch(self, method, path, data, event):
        if method == "GET" and path == "/v1/status":
            with self.state:
                return dict(version=__version__, provider=self.opts.provider, model=self.opts.model,
                            allowApply=self.opts.allow_apply, active=next(iter(self.active), None), activeSessions=list(self.active))
        match = re.fullmatch(r"/v1/sessions/([0-9a-f]{32})(?:/(prompt|apply|discard|cancel|fork|retry|select))?", path)
        if method != "GET":
            allowed = {"revision"} if match else set()
            if match and match[2] == "prompt":
                allowed.update(("mode", "text"))
            if match and match[2] == "select":
                allowed.add("files")
            if match and match[2] == "apply":
                allowed.add("confirm")
            if data.keys() - allowed:
                raise Problem(400, "Unexpected request field.")
        if method == "POST" and match and match[2] == "cancel":
            with self.state:
                turn = self.active.get(match[1])
                if not turn or type(data.get("revision")) is not int or turn[0] != data["revision"]:
                    raise Problem(409, "No matching active turn.")
                turn[1].set()
                return dict(cancelling=True)
        if not self.gate.acquire(blocking=False):
            raise Problem(409, "Workspace busy.")
        try:
            if self.active and (self.limit == 1 or path == "/v1/shutdown"
                                or match and (match[1] in self.active or match[2] == "apply")):
                raise Problem(409, "Workspace busy.")
            if self.stopping:
                raise Problem(409, "Server stopping.")
            if method == "POST" and path == "/v1/shutdown":
                self.stopping = True
                self.shutdown()
                return dict(stopped=True)
            if method == "GET" and path == "/v1/catalogue":
                opts = self.opts
                return dict(models=providers.catalogue(opts.provider, opts.port, opts.keys))
            if method == "GET" and path == "/v1/capabilities":
                opts = self.opts
                if not opts.model:
                    raise Problem(409, "Select a model first.")
                return dict(model=providers.inspect_model(opts.provider, opts.port, opts.model, opts.keys))
            if method == "GET" and path == "/v1/models":
                return dict(models=providers.model_ids(self.opts.provider, self.opts.port, self.opts.keys))
            if path == "/v1/sessions" and method == "GET":
                return dict(sessions=[dict(id=s.id, revision=s.revision, pending=bool(s.proposal))
                                      for s in self.sessions.values()])
            if path == "/v1/sessions" and method == "POST":
                if len(self.sessions) >= 8:
                    raise Problem(409, "Close a session first.")
                session = Session()
                self.save(session)
                self.sessions[session.id] = session
                return session.view()
            if not match or match[1] not in self.sessions:
                raise Problem(404, "Unknown resource.")
            session, action = self.sessions[match[1]], match[2]
            if not action and method == "GET":
                return session.view()
            if not ((action and method == "POST") or (not action and method == "DELETE")):
                raise Problem(405, "Method not allowed.")
            if type(data.get("revision")) is not int or data["revision"] != session.revision:
                raise Problem(409, "Refresh the session revision.")
            if not action:
                if self.folder:
                    (self.folder / (session.id + ".json")).unlink(missing_ok=True)
                del self.sessions[session.id]
                return dict(closed=True)
            if action == "fork":
                if len(self.sessions) >= 8:
                    raise Problem(409, "Close a session first.")
                branch = Session(history=copy.deepcopy(session.history))
                self.save(branch)
                self.sessions[branch.id] = branch
                return branch.view()
            if action in ("prompt", "retry"):
                if len(self.active) >= self.limit:
                    raise Problem(409, "All workers busy.")
                if action == "retry":
                    if not session.task or not session.work:
                        raise Problem(409, "No recoverable job.")
                    data = dict(_resume=copy.deepcopy(session.task))
                with self.state:
                    self.active[session.id] = (session.revision, threading.Event())
                self.gate.release()
                try:
                    return self.prompt(session, data, event)
                finally:
                    self.gate.acquire()
                    with self.state:
                        del self.active[session.id]
            if not session.proposal:
                raise Problem(409, "No pending proposal.")
            if action == "select":
                files = data.get("files")
                if (not session.work or not isinstance(files, list) or not files
                        or not all(isinstance(p, str) and p in session.work.edits for p in files)):
                    raise Problem(400, "Select pending files.")
                work = self.workspace()
                if jobs.snapshot(work) != session.snapshot:
                    raise Problem(409, "Project changed.")
                self.stage(work, {p: session.work.edits[p] for p in files})
                revised = copy.copy(session)
                revised.revision += 1
                revised.work = work
                if session.task:
                    revised.task = dict(session.task, edits=work.edits.copy(), test=None, issues=[],
                                        review=[], status="needs-review")
                revised.proposal = self.proposal(work, revised.task)
                self.save(revised)
                self.sessions[session.id] = revised
                return revised.view()
            if action == "apply":
                if not session.work or session.task and session.proposal["status"] != "verified":
                    raise Problem(409, "A fresh verified proposal is required.")
                if not self.opts.allow_apply or data.get("confirm") is not True:
                    raise Problem(403, "Review, enable --allow-apply and confirm explicitly.")
                if session.proposal["findings"]:
                    raise Problem(409, "Resolve cross-file findings before applying.")
                try:
                    if session.head != changes.revision(session.work):
                        raise Problem(409, "Git revision changed. Run the task again.")
                    if session.snapshot and jobs.snapshot(self.workspace()) != session.snapshot:
                        raise Problem(409, "Workspace changed since verification. Run the task again.")
                    Changes(self.opts).apply(session.work)
                except (ValueError, OSError, subprocess.SubprocessError):
                    raise Problem(409, "Apply blocked. Check workspace changes or recovery state.") from None
                session.resolve("applied")
            else:
                session.resolve("discarded")
            self.save(session)
            return session.view()
        finally:
            self.gate.release()


class Handler(BaseHTTPRequestHandler):
    timeout = 15
    streaming = False

    def log_message(self, *args):
        pass

    def headers_for(self, status, mime, length=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.end_headers()

    def respond(self, result, status=200):
        data = json.dumps(result).encode()
        self.headers_for(status, "application/json", len(data))
        self.wfile.write(data)

    def event(self, name, data):
        if not self.streaming:
            if self.headers.get("Accept") != "text/event-stream":
                return
            self.headers_for(200, "text/event-stream")
            self.streaming = True
        self.wfile.write(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode())
        self.wfile.flush()

    def read_data(self):
        headers = self.headers
        host = headers.get_all("Host")
        local = host == [self.server.host] or (self.server.server_port == 80 and host == ["127.0.0.1"])
        if not local or "Origin" in headers or "Sec-Fetch-Site" in headers:
            raise Problem(403, "Local clients only.")
        auth = headers.get_all("Authorization", [])
        if len(auth) != 1 or not secrets.compare_digest(auth[0].encode(), ("Bearer " + self.server.token).encode()):
            raise Problem(401, "Bearer token required.")
        if "Transfer-Encoding" in headers or len(headers.get_all("Content-Length", [])) > 1:
            raise Problem(400, "Invalid framing.")
        length = headers.get("Content-Length", "0")
        if not re.fullmatch("[0-9]{1,9}", length) or int(length) > 512000:
            raise Problem(413, "Invalid request size.")
        if self.command == "GET":
            if int(length):
                raise Problem(400, "Unexpected body.")
            return {}
        if headers.get_content_type() != "application/json":
            raise Problem(415, "JSON required.")
        raw = self.rfile.read(int(length))
        try:
            data = json.loads(raw.decode())
            json.dumps(data, ensure_ascii=False).encode()
        except (ValueError, RecursionError):
            raise Problem(400, "Invalid JSON.") from None
        if len(raw) != int(length) or not isinstance(data, dict):
            raise Problem(400, "Expected a JSON object.")
        return data

    def handle_request(self):
        try:
            result = self.server.dispatch(self.command, self.path, self.read_data(), self.event)
        except Problem as exc:
            error = dict(error=str(exc), status=exc.status)
        except (BrokenPipeError, ConnectionResetError):
            return
        except providers.ProviderTimeout:
            error = dict(error="Provider timed out. Check the local inference timeout and model size.", status=504)
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
            error = dict(error="Check provider, model or workspace availability.", status=502)
        except Exception:
            error = dict(error="Unexpected server error.", status=500)
        else:
            if self.streaming:
                return self.event("result", result)
            return self.respond(result)
        if self.streaming:
            return self.event("error", error)
        return self.respond(error, error["status"])

    do_GET = do_POST = do_DELETE = handle_request


def detach(opts):
    entry = Path(sys.argv[0]).resolve()
    if entry.suffix != ".pyz":
        entry = Path(__file__).resolve().with_name("start.py")
    cmd = [sys.executable]
    if not getattr(sys, "frozen", False):
        cmd.extend(["-I", "-X", "utf8", str(entry)])
    cmd.extend(["serve", "--lite", "--repo=" + str(opts.repo.resolve()), "--provider=" + opts.provider,
                "--steps=" + str(opts.steps), "--listen-port=" + str(opts.listen_port)])
    for name in ("port", "model", "agent"):
        if getattr(opts, name) is not None:
            cmd.append("--" + name + "=" + str(getattr(opts, name)))
    cmd.append("--concurrent=" + str(opts.concurrent))
    for command in opts.check:
        cmd.append("--check=" + command)
    for name in ("persist_sessions", "no_save", "no_stream", "include_untracked", "allow_apply"):
        if getattr(opts, name):
            cmd.append("--" + name.replace("_", "-"))
    for name in ("image", "rounds", "context_chars", "test_timeout", "task_minutes", "review_model"):
        cmd.append("--" + name.replace("_", "-") + "=" + str(getattr(opts, name)))
    if opts.test:
        cmd.extend(["--test", *opts.test])
    flags = (dict(creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
             if os.name == "nt" else dict(start_new_session=True))
    # Keep the launch directory movable on Windows. The workspace path is absolute.
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, cwd=Path(sys.executable).resolve().parent, **flags)
    with proc.stdout:
        ready = proc.stdout.readline(2048)
    if not ready:
        proc.wait()
        raise ValueError("Server failed to start. Retry without --background for details.")
    print(ready.decode().strip(), flush=True)


def serve(opts):
    if opts.background:
        detach(opts)
        return 0
    with Service(opts) as server:
        print(json.dumps(dict(url="http://" + server.host, token=server.token, pid=os.getpid())), flush=True)
        server.serve_forever(poll_interval=0.1)
    return 0
