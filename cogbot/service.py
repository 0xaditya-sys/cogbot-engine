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

    def view(self):
        return dict(id=self.id, revision=self.revision, proposal=self.proposal)

    def resolve(self, decision):
        if self.history:
            self.history[-1]["content"] += "\n[Cogbot: proposal " + decision + ".]"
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
        self.active = None
        self.stopping = False
        super().__init__(("127.0.0.1", opts.listen_port), Handler)
        self.host = "127.0.0.1:" + str(self.server_port)

    def workspace(self):
        work = Workspace(self.opts.repo, self.opts.include_untracked)
        if work.root != self.opts.repo:
            raise ValueError("Select the project root with --repo.")
        return work

    def prompt(self, session, data, event):
        task, mode = data.get("text"), data.get("mode", "plan")
        if session.proposal:
            raise Problem(409, "Apply or discard the pending proposal first.")
        if mode not in ("plan", "review", "code", "auto", "parallel") or not isinstance(task, str) or not task.strip():
            raise Problem(400, "Provide text and a plan, review or code mode.")
        autonomous = mode in ("auto", "parallel")
        if autonomous and (not self.opts.test or len(task) > 8000):
            raise Problem(409, "Auto requires a server-side Docker test command and a goal under 8001 characters.")
        opts = copy.copy(self.opts)
        if not opts.model:
            raise Problem(409, "Restart with --model ID.")
        if len(task) > 100000 or sessions.sensitive(task, opts) or self.token in task:
            raise Problem(400, "Oversized or sensitive prompt.")
        opts.mode, opts.history, opts.usage = mode, list(session.history), Usage(opts)
        cancel = threading.Event()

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

        with self.state:
            self.active = (session.id, session.revision, cancel)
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
            snapshot = jobs.snapshot(work) if autonomous else None
            if autonomous:
                opts.timeline, opts.service = tools.timeline, True
                try:
                    state = autonomy.verified(work, opts, task, lambda row: event("phase", row), check,
                                              parallel=mode == "parallel")
                except ValueError:
                    raise Problem(422, "Autonomous verification failed. No edits retained.") from None
                answer = jobs.describe(dict(state, id=session.id))
            else:
                answer = engine.portable(tools, opts, task)
            check()
            proposal = None
            if work.edits:
                if mode != "code" and not autonomous:
                    raise Problem(403, "Read-only turn.")
                proposal = dict(files=sorted(work.edits), deleted=sorted(
                    p for p, value in work.edits.items() if value is None),
                    diff="".join(work.diff()), findings=contracts.findings(work))
            payload = [answer, proposal]
            if (sessions.sensitive(payload, opts) or sessions.sensitive(work.edits, opts)
                    or len(encoded := json.dumps(payload)) > 8_000_000 or self.token in encoded):
                raise Problem(422, "Sensitive or oversized result withheld.")
            history = opts.history + [dict(role="user", content=task), dict(role="assistant", content=answer)]
            while len(history) > 24 or sum(len(m["content"]) for m in history) > 60000:
                del history[:2]
            with self.state:
                check()
                session.history = history
                session.head = head
                session.snapshot = snapshot
                session.proposal = proposal
                session.work = work if proposal else None
                session.revision += 1
                self.active = None
            return dict(**session.view(), answer=answer)
        finally:
            with self.state:
                self.active = None

    def dispatch(self, method, path, data, event):
        if method == "GET" and path == "/v1/status":
            with self.state:
                return dict(version=__version__, provider=self.opts.provider, model=self.opts.model,
                            allowApply=self.opts.allow_apply, active=self.active[0] if self.active else None)
        match = re.fullmatch(r"/v1/sessions/([0-9a-f]{32})(?:/(prompt|apply|discard|cancel))?", path)
        if method != "GET":
            allowed = {"revision"} if match else set()
            if match and match[2] == "prompt":
                allowed.update(("mode", "text"))
            if match and match[2] == "apply":
                allowed.add("confirm")
            if data.keys() - allowed:
                raise Problem(400, "Unexpected request field.")
        if method == "POST" and match and match[2] == "cancel":
            with self.state:
                if (not self.active or type(data.get("revision")) is not int
                        or self.active[:2] != (match[1], data["revision"])):
                    raise Problem(409, "No matching active turn.")
                self.active[2].set()
                return dict(cancelling=True)
        if not self.gate.acquire(blocking=False):
            raise Problem(409, "Workspace busy.")
        try:
            if self.stopping:
                raise Problem(409, "Server stopping.")
            if method == "POST" and path == "/v1/shutdown":
                self.stopping = True
                self.shutdown()
                return dict(stopped=True)
            if method == "GET" and path == "/v1/models":
                return dict(models=providers.model_ids(self.opts.provider, self.opts.port, self.opts.keys))
            if path == "/v1/sessions" and method == "GET":
                return dict(sessions=[dict(id=s.id, revision=s.revision, pending=bool(s.proposal))
                                      for s in self.sessions.values()])
            if path == "/v1/sessions" and method == "POST":
                if len(self.sessions) >= 8:
                    raise Problem(409, "Close a session first.")
                session = Session()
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
                del self.sessions[session.id]
                return dict(closed=True)
            if action == "prompt":
                return self.prompt(session, data, event)
            if not session.proposal:
                raise Problem(409, "No pending proposal.")
            if action == "apply":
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
    for name in ("no_save", "no_stream", "include_untracked", "allow_apply"):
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
