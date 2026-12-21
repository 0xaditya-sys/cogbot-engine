"""Local review, undo and Git operations. No remote operations or automatic commits."""
import copy
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time

from . import sessions
from .runner import authorize
from .workspace import checked_path, safe_display, SECRET


def git(work, *args, optional=False):
    if not work.git:
        raise ValueError("This project has no Git repository.")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_LITERAL_PATHSPECS="1", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    result = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(work.root), *args],
                            stdin=subprocess.DEVNULL, env=env, capture_output=True, timeout=45)
    if result.returncode:
        if optional:
            return ""
        raise ValueError(result.stderr.decode(errors="replace")[:1000] or "Git command failed.")
    return result.stdout.decode(errors="replace").rstrip("\r\n")


def branch(work):
    if not work.git:
        return ""
    return (git(work, "symbolic-ref", "--short", "-q", "HEAD", optional=True)
            or git(work, "rev-parse", "--short", "HEAD", optional=True) or "detached")


def revision(work):
    return [branch(work), git(work, "rev-parse", "--verify", "HEAD", optional=True)] if work.git else []


def dirty(work, path):
    return bool(git(work, "status", "--porcelain", "--untracked-files=all", "--", path))


class Changes:
    def __init__(self, opts):
        self.opts = opts
        self.private = getattr(opts, "no_save", False)
        self.memory = []

    def folder(self, work):
        base = sessions.folder(work)
        return base.parent.parent / "undo" / base.name

    def save(self, work):
        if not work.edits:
            return None
        entries = {}
        for name, new in work.edits.items():
            work.validate(name)
            old = work.base.get(name)
            entries[name] = [old, sessions.digest(new), bool(work.git and dirty(work, name))]
        record = dict(files=entries, revision=revision(work), project=self.folder(work).name)
        key = f"{time.time_ns()}-{secrets.token_hex(4)}"
        if self.private:
            self.memory.append((key, record))
            return key
        if sessions.sensitive(record, self.opts):
            raise ValueError("Sensitive checkpoint blocked. Restart with --no-save for memory-only undo.")
        folder = self.folder(work)
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        target = folder / (key + ".json")
        with tempfile.NamedTemporaryFile(dir=folder, mode="w", encoding="utf8", delete=False) as tmp:
            json.dump(record, tmp, ensure_ascii=False)
        os.replace(tmp.name, target)
        return key

    def items(self, work):
        if self.private:
            return [k for k, _ in reversed(self.memory)]
        return sorted((p.stem for p in self.folder(work).glob("*.json")
                       if not p.is_symlink() and p.is_file()), reverse=True)

    def drop(self, work, key):
        if self.private:
            self.memory = [(k, r) for k, r in self.memory if k != key]
        else:
            (self.folder(work) / (key + ".json")).unlink()

    def latest(self, work):
        keys = self.items(work)
        if not keys:
            raise ValueError("No applied checkpoint for this project.")
        key = keys[0]
        if self.private:
            return self.memory[-1]
        path = self.folder(work) / (key + ".json")
        record = json.loads(path.read_text(encoding="utf8"))
        if (not isinstance(record, dict) or record.get("project") != self.folder(work).name or
                not isinstance(record.get("files"), dict) or not record["files"]):
            raise ValueError("Invalid checkpoint.")
        return key, record

    def apply(self, work):
        from .contracts import validate_snapshot
        validate_snapshot(work, self.opts)
        key = self.save(work)
        try:
            return work.apply()
        except ValueError:
            if key:
                self.drop(work, key)
            raise

    def verify(self, work, record):
        if record["revision"] != revision(work):
            raise ValueError("Git branch or HEAD changed since apply. Review manually.")
        for name, (old, digest, _) in record["files"].items():
            path = checked_path(work.root, name)
            if (not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > 524288 or
                    sessions.digest(path.read_bytes().decode()) != digest):
                raise ValueError(f"{name} changed since apply. Refusing to overwrite it.")

    def undo(self, work):
        key, record = self.latest(work)
        self.verify(work, record)
        files = record["files"]
        restore = copy.copy(work)
        restore.root, restore.base, restore.edits, restore.cache = work.root, {}, {}, {}
        remove = []
        for name, (old, digest, _) in files.items():
            current = checked_path(work.root, name).read_bytes().decode()
            restore.base[name] = current
            if old is None:
                remove.append(name)
            else:
                restore.edit(name, current, old, whole=True)
        preview = "".join(restore.diff()) + "".join(f"Delete newly created file {n}\n" for n in remove)
        authorize("Undo latest apply\n" + preview, "undo")
        self.verify(work, record)
        restore.apply()
        for name in remove:
            restore.validate(name).unlink()
        self.drop(work, key)
        print("Restored " + safe_display(", ".join(files)))

    def commit(self, work, message):
        if not message or SECRET.search(message):
            raise ValueError("Supply a commit message without credentials.")
        key, record = self.latest(work)
        self.verify(work, record)
        files = record["files"]
        new = [n for n, entry in files.items() if entry[0] is None]
        for name, (_, _, was_dirty) in files.items():
            if was_dirty or git(work, "diff", "--cached", "--name-only", "--", name):
                raise ValueError(f"{name} has other changes. Review and commit it manually.")
        if not work.git:
            raise ValueError("This project has no Git repository.")
        diff = git(work, "diff", "--no-ext-diff", "--no-textconv", "--", *files)
        for name in new:
            diff += f"\nNew file {name}\n" + checked_path(work.root, name).read_bytes().decode()
        authorize(f"Commit only these files on {branch(work)}. Local Git hooks may run.\n{diff}\n{message}", "commit")
        self.verify(work, record)
        if new:
            git(work, "add", "--", *new)
        print(safe_display(git(work, "commit", "--only", "-m", message, "--", *files)))
        self.drop(work, key)


def command(session, cmd, arg):
    work, changes = session.work, session.changes
    if cmd == "/git":
        print(safe_display(git(work, "status", "--short", "--branch")))
        return
    if cmd == "/checkpoints":
        keys = changes.items(work)
        if not keys:
            print("No applied checkpoints.")
        else:
            key, record = changes.latest(work)
            print(f"{len(keys)} applied checkpoints · latest {key}")
            print(safe_display(", ".join(record["files"])))
        return
    if cmd == "/branch" and not arg:
        print(safe_display(git(work, "branch", "--list")))
        return
    if work.edits:
        raise ValueError("Apply or discard pending proposals first.")
    if cmd == "/undo":
        changes.undo(work)
    elif cmd == "/commit":
        changes.commit(work, arg)
    else:
        if not arg or arg.startswith("-") or arg == "HEAD":
            raise ValueError("Provide a local branch name.")
        git(work, "check-ref-format", "refs/heads/" + arg)
        if git(work, "status", "--porcelain"):
            raise ValueError("Switch branches from a clean working tree.")
        create = cmd == "/branch"
        if not create:
            git(work, "show-ref", "--verify", "refs/heads/" + arg)
        action = "Create and switch to" if create else "Switch to"
        authorize(f"{action} {arg}. Local Git hooks may run.", "switch")
        git(work, "switch", "--no-guess", *(["-c"] if create else []), arg)
        print("On " + safe_display(branch(work)))
        session.reset()
    session.refresh(force=True)
