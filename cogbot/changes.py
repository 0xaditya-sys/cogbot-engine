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
        modes = {p: checked_path(work.root, p).stat().st_mode & 0o777 for p in entries if p in work.base}
        record = dict(files=entries, revision=revision(work), project=self.folder(work).name, modes=modes)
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
            tmp.flush()
            os.fsync(tmp.fileno())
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

    def journal(self, work):
        return self.folder(work) / "applying"

    def apply(self, work):
        from .contracts import validate_snapshot
        from .refactor import orphaned
        if not work.edits:
            return []
        if policy := getattr(self.opts, "policy", None):
            from .agents import check_paths
            from .contracts import findings
            check_paths(policy, {}, work.edits)
            issues = findings(work)
            if issues:
                raise ValueError(issues[0])
        validate_snapshot(work, self.opts)
        problems = orphaned(work)
        if problems:
            raise ValueError(problems[0])
        journal = self.journal(work)
        if self.private:
            if journal.exists():
                raise ValueError("Run /recover with saved sessions enabled first.")
            self.save(work)
            try:
                return work.apply()
            except ValueError:
                self.memory.pop()
                raise
        journal.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        from .jobs import exclusive
        with exclusive(journal):
            if journal.exists():
                raise ValueError("Interrupted apply. Review /recover before applying again.")
            key = self.save(work)
            with journal.open("x", encoding="ascii") as f:
                f.write(key)
                f.flush()
                os.fsync(f.fileno())
            try:
                result = work.apply(key)
            except ValueError:
                journal.unlink()
                self.drop(work, key)
                raise
            journal.unlink()
            return result

    def clean_staging(self, work, key, record):
        from .workspace import MAX_FILE
        from collections import defaultdict
        expected = defaultdict(set)
        for name, (old, digest, _) in record["files"].items():
            parent = checked_path(work.root, name).parent
            expected[parent].update((sessions.digest(old), digest))
        for parent, versions in expected.items():
            for tmp in parent.glob(f".cogbot-stage-{key}-*"):
                if tmp.is_symlink() or not tmp.is_file() or tmp.stat().st_size > MAX_FILE:
                    continue
                import hashlib
                if hashlib.sha256(tmp.read_bytes()).hexdigest() in versions:
                    tmp.unlink()

    def inspect(self, work, record, partial=False):
        if record["revision"] != revision(work):
            raise ValueError("Git branch or HEAD changed since apply. Review manually.")
        changed = {}
        for name, (old, digest, _) in record["files"].items():
            path = checked_path(work.root, name)
            current = None
            if os.path.lexists(path):
                from .workspace import MAX_FILE
                linked = path.stat().st_nlink != 1
                if linked and partial and path.stat().st_nlink == 2:
                    key = self.journal(work).read_text(encoding="ascii")
                    linked = not any(not p.is_symlink() and p.samefile(path)
                                     for p in path.parent.glob(f".cogbot-stage-{key}-*"))
                if not path.is_file() or linked or path.stat().st_size > MAX_FILE:
                    raise ValueError(f"{name} changed since apply.")
                current = path.read_bytes().decode()
            if partial and current == old:
                continue
            if sessions.digest(current) != digest:
                raise ValueError(f"{name} changed since apply. Refusing to overwrite it.")
            changed[name] = current
        return changed

    def verify(self, work, record):
        self.inspect(work, record)

    def undo(self, work, recover=False):
        from .jobs import exclusive
        from contextlib import nullcontext
        journal = self.journal(work)
        if recover and (self.private or not journal.is_file()):
            raise ValueError("No interrupted apply to recover.")
        with (nullcontext() if self.private else exclusive(journal)):
            if journal.exists() and not recover:
                raise ValueError("Use /recover to inspect the interrupted batch.")
            key, record = self.latest(work)
            if recover and journal.read_text(encoding="ascii") != key:
                raise ValueError("Unexpected journal. Inspect the worktree and checkpoint manually.")
            saved = self.inspect(work, record, recover)
            restore = copy.copy(work)
            restore.base, restore.edits, restore.cache = {}, {}, {}
            restore.restore_modes = record.get("modes", {})
            for name, current in saved.items():
                old = record["files"][name][0]
                if current is not None:
                    restore.base[name] = current
                if old is None:
                    restore.remove(name)
                else:
                    restore.edit(name, current or "", old, whole=True)
            preview = "".join(restore.diff()) or "Files already match the original snapshot."
            authorize(("Recover interrupted apply" if recover else "Undo latest apply") + "\n" + preview, "undo")
            if self.inspect(work, record, recover) != saved:
                raise ValueError("Files changed during review.")
            if not recover and not self.private:
                journal.write_text(key, encoding="ascii")
            if recover:
                self.clean_staging(work, key, record)
            restore.apply(None if self.private else key)
            if not self.private:
                journal.unlink()
            self.drop(work, key)
            print("Restored " + safe_display(", ".join(saved)))

    def commit(self, work, message):
        if self.journal(work).exists():
            raise ValueError("Resolve /recover before committing.")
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
    if cmd in ("/undo", "/recover"):
        changes.undo(work, cmd == "/recover")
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
