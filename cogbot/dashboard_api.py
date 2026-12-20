"""Single-project workbench. Only the serialized action channel can change a session."""
import os
import re
import secrets
import threading

from . import __version__, changes, issues, jobs, providers, runner, sessions, shell


def remote(work):
    if work.git:
        origin = changes.git(work, "config", "--get", "remote.origin.url", optional=True)
        match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
                             r"([\w-]+/[\w.-]+?)(?:\.git)?/?", origin)
        if match and match[1].split("/")[-1] not in (".", ".."):
            return "https://github.com/" + match[1]
    return ""


class Dashboard:
    def __init__(self, opts):
        self.lock = threading.Lock()
        self.condition = threading.Condition()
        self.prompt = self.answer = None
        self.stream = ""
        self.revision = 0
        self.session = session = shell.Session(opts)
        opts.display = self
        opts.access = "files"
        if opts.resume:
            session.resume(opts.resume)
        else:
            session.refresh()
        self.opts = opts
        self.root = session.work
        self.closed = False

    def __call__(self, text, *args, **kwargs):
        if isinstance(text, str):
            self.stream = (self.stream + text)[-64000:]

    def finish(self, answer):
        self.stream = ""

    def approve(self, details, word):
        if sessions.sensitive(details, self.opts):
            raise ValueError("Sensitive approval blocked.")
        with self.condition:
            self.prompt = dict(id=secrets.token_hex(16), details=details, word=word)
            self.answer = None
            try:
                self.condition.wait_for(lambda: self.closed or self.answer is not None, 180)
                return self.answer is True and not self.closed
            finally:
                self.prompt = None

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify_all()

    def tasks(self):
        if self.opts.no_save:
            return []
        directory = jobs.directory(self.root)
        result = []
        paths = sorted(directory.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        for path in paths[:30]:
            try:
                data = jobs.load(path)
                if sessions.sensitive(data, self.opts):
                    continue
                result.append(dict(id=data["id"], status=data["status"], goal=data["goal"],
                                   step=data["cursor"], total=len(data["plan"]), files=len(data["edits"]),
                                   finished=data["status"] in jobs.FINISHED,
                                   parallel=data.get("parallel", False), workers=data.get("workers", []),
                                   detail=jobs.describe(data), usage=data.get("usage", "")))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return result

    def recent(self):
        if self.opts.no_save:
            return []
        result = []
        for stamp, key in sessions.entries(self.root)[:20]:
            try:
                data = sessions.load(self.root, key)
                if data["messages"] and not sessions.sensitive(data, self.opts):
                    result.append(dict(id=key, title=data["messages"][0]["content"][:90],
                                       model=data["connection"][1], time=stamp // 1000000))
            except (OSError, ValueError, TypeError, KeyError):
                continue
        return result

    def state(self):
        s, o = self.session, self.opts
        w = s.work
        return dict(rev=self.revision, project=w.root.name, root=str(w.root), version=__version__,
                    git=w.git, branch=changes.branch(w), remote=remote(w),
                    files=sorted(w.files()), edits=sorted(w.edits), skipped=w.skipped,
                    diff=[dict(path=p, lines=lines[2:]) for p, lines in w.file_diffs()], messages=list(s.messages), recent=self.recent(), session=s.session_id,
                    mode=o.mode, runtime=o.runtime, provider=o.provider, model=o.model, port=o.port,
                    providers={k: bool(v[1]) for k, v in providers.PROVIDERS.items()},
                    usage=o.usage.report(), stats=[dict(provider=k[0], model=k[1], calls=v[0],
                        input=v[1], output=v[2], cost=v[3], unknown=v[4], estimated=v[5])
                        for k, v in o.usage.rows.items()],
                    sandbox=w.sandbox, image=w.image, private=o.no_save, saved=s.saved)

    def request(self, data):
        action = data["action"]
        if action == "live":
            return dict(prompt=self.prompt, stream=self.stream, tasks=self.tasks(), busy=self.lock.locked())
        if action == "approve":
            with self.condition:
                if not self.prompt or self.prompt["id"] != data["id"] or self.answer is not None:
                    raise ValueError("Approval expired.")
                self.answer = data["allow"] is True
                self.condition.notify_all()
                return {}
        if not self.lock.acquire(False):
            raise ValueError("Another action is in progress.")
        token = runner.APPROVER.set(self.approve)
        try:
            if action == "state":
                return self.state()
            if data.get("rev") != self.revision:
                raise ValueError("Workspace changed. Reload before continuing.")
            if action == "read":
                path = data["path"]
                text = self.session.work.files().get(path)
                if text is None:
                    raise ValueError("Unknown project file.")
                return dict(text=text, original=sessions.digest(text))
            self.revision += 1
            result = self.perform(action, data)
            return dict(state=self.state(), result=result)
        finally:
            self.stream = ""
            runner.APPROVER.reset(token)
            self.lock.release()

    def perform(self, action, data):
        s, o = self.session, self.opts
        w = s.work
        text = data.get("text", "")
        if not isinstance(text, str) or len(text) > 600000 or sessions.sensitive(text, o):
            raise ValueError("Invalid, oversized or sensitive input.")
        if action in {"model", "models", "new", "resume", "refresh", "issue", "collect", "start", "continue"} and w.edits:
            raise ValueError("Review and apply or discard pending edits first.")
        if action == "ask":
            mode = data["mode"]
            if mode not in {"code", "plan", "review"} or not text.strip():
                raise ValueError("Choose a mode and enter a request.")
            o.mode = mode
            s.ask(text)
        elif action == "edit":
            path = data["path"]
            old = w.files().get(path)
            if data.get("original") != sessions.digest(old):
                raise ValueError("The editor is stale. Reopen the file.")
            if old is not None and "\r\n" in old and "\n" not in old.replace("\r\n", ""):
                text = text.replace("\r\n", "\n").replace("\n", "\r\n")
            w.edit(path, old or "", text, whole=True)
            s.checkpoint()
        elif action == "apply":
            if not w.edits or data.get("confirm") != "apply":
                raise ValueError("Review the current changes before applying.")
            files = s.changes.apply(w)
            s.loaded = True
            s.checkpoint()
            return f"Applied {len(files)} file(s)"
        elif action == "discard":
            w.edits.clear()
            s.checkpoint()
            s.refresh(force=True)
        elif action == "refresh":
            s.refresh(force=True)
        elif action == "new":
            s.reset()
            s.refresh(force=True)
        elif action == "resume" and not o.no_save:
            s.resume(data["id"])
        elif action in ("model", "models"):
            name, port = data["provider"], data.get("port")
            if name not in providers.PROVIDERS:
                raise ValueError("Unknown provider.")
            hosted = bool(providers.PROVIDERS[name][1])
            if port is not None and (hosted or type(port) is not int or not 1 <= port <= 65535):
                raise ValueError("Invalid local port.")
            key = data.get("key")
            if key:
                if not hosted or not key.isascii() or not key.isprintable() or " " in key or len(key) > 2500:
                    raise ValueError("Invalid API key.")
                o.keys.set(name, key)
            if action == "models":
                return providers.model_ids(name, port, o.keys)
            if not providers.valid_id(text):
                raise ValueError("Enter a valid model ID.")
            before = sessions.connection(o)
            shell.choose(o, name, text, port)
            if before != sessions.connection(o) or key:
                s.reset()
        elif action == "ping":
            if not o.model:
                raise ValueError("Select a model first.")
            providers.probe(o.provider, o.port, o.model, o.keys, o.usage)
            return "Connected to " + o.model
        elif action == "terminal":
            if not text.strip() or len(text) > 4096:
                raise ValueError("Enter a command up to 4096 characters.")
            command = (["cmd.exe", "/d", "/c"] if w.sandbox == "host" and os.name == "nt"
                       else ["/bin/sh", "-c"])
            code, output = runner.execute(w, [*command, text])
            return dict(code=code, output=output)
        elif action == "issue":
            o.mode = "code"
            issues.handle(s, text.strip())
        elif action == "git" and w.git:
            return dict(status=changes.git(w, "status", "--short", "--branch")[:16000],
                        branches=changes.git(w, "branch", "--format=%(refname:short)").splitlines())
        elif action in {"commit", "switch", "branch", "undo"}:
            if action != "undo" and not text.strip():
                raise ValueError("Enter a branch or commit message.")
            changes.command(s, "/" + action, text.strip())
        elif action in {"start", "collect", "cancel", "continue"}:
            o.mode = "code"
            if action == "start":
                goal = text.strip()
                if goal.startswith("--parallel "):
                    raise ValueError("Choose Parallel mode instead of a command prefix.")
                jobs.handle(s, "/background", ("--parallel " if data.get("parallel") else "") + goal)
            else:
                jobs.handle(s, "/" + action, data["id"], detached=True)
        else:
            raise ValueError("Unknown or disabled action.")
