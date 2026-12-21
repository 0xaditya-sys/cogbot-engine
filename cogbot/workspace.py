"""A bounded snapshot of project text files with an in-memory edit overlay."""
import difflib
import hashlib
from collections.abc import Mapping
import os
import ntpath
from pathlib import Path, PureWindowsPath
import re
import stat
import subprocess
import tempfile
import threading

from .index import RepoIndex

MAX_FILE = 2 * 1024 * 1024
MAX_TOTAL = 32 * 1024 * 1024
PRIVATE = {".git", ".ssh", ".aws", ".gnupg", ".venv", "node_modules",
           ".cogbot", ".hg", ".svn", ".npmrc", ".pypirc", ".netrc", ".git-credentials",
           "id_rsa", "id_ed25519", "credentials.json", "secrets.json"}
SECRET = re.compile(
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|"
    r"\b(?:AIza[\w-]{30,}|gh[pousr]_[\w]{30,}|github_pat_[\w]{30,}|sk-[\w-]{20,}|AKIA[A-Z0-9]{16})|"
    r"""(?i:\b(?:api[_-]?key|password|secret|token)\b['"]?\s*[:=]\s*['"][^\r\n'"]{8,}['"])"""
)


def safe_display(value):
    return "".join(c if c.isprintable() or c in "\n\t" else ascii(c)[1:-1] for c in value)


def reserved_name(part):
    # ntpath implements Windows rules on all platforms starting with Python 3.13.
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(part)
    return PureWindowsPath(part).is_reserved()


def checked_path(root, name):
    parts = name.split("/")
    if (not name or "\\" in name or ":" in name or PureWindowsPath(name).drive
            or any(not c.isprintable() for c in name)):
        raise ValueError("invalid relative path")
    path = root
    for part in parts:
        key = part.casefold()
        if (key in PRIVATE or key in {"", ".", ".."} or key.startswith(".env")
                or key.endswith((".pem", ".key", ".p12", ".pfx", ".jks", ".", " "))
                or reserved_name(part)):
            raise ValueError("excluded path")
        path = path / part
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise ValueError("linked path")
    if not path.resolve().is_relative_to(root):
        raise ValueError("outside workspace")
    return path


def findings(name, content):
    for number, line in enumerate(content.splitlines(), 1):
        if SECRET.search(line):
            yield f"{name}:{number} possible embedded credential (content excluded)"
        if name.startswith(".github/workflows/"):
            if re.search(r"^\s*permissions:\s*write-all\b", line):
                yield f"{name}:{number} prefer job-specific read/write permissions"
            if re.search(r"^\s*-?\s*uses:\s*[^@\s]+@(?![0-9a-fA-F]{40}\b)", line):
                yield f"{name}:{number} consider pinning this action to a commit"


def project_files(directory, include_untracked=False):
    # Discover .git upwards so invoking Cogbot from a package sees its parent project.
    repo = next((d for d in (directory, *directory.parents) if (d / ".git").exists()), None)
    if repo is not None:
        args = ["git", "-c", "core.fsmonitor=false", "-C", str(repo), "ls-files", "-z", "--cached"]
        if include_untracked:
            args.extend(["--others", "--exclude-standard"])
        tracked = subprocess.check_output(args, timeout=30)
        return repo, sorted(set(os.fsdecode(tracked).split("\0")) - {""}), True
    if directory in (Path.home().resolve(), Path(directory.anchor)) or not directory.is_dir():
        raise ValueError("Start Cogbot inside a project folder.")
    names = []
    for base, folders, files in os.walk(directory, followlinks=False):
        folder = Path(base)
        folders[:] = sorted(f for f in folders if not f.startswith(".")
                            and f.casefold() not in PRIVATE | {"build", "dist", "venv", "__pycache__", "target"}
                            and not (folder / f).is_symlink()
                            and not getattr(folder / f, "is_junction", lambda: False)()
                            and not (folder / f / ".git").exists())
        names.extend((folder / f).relative_to(directory).as_posix() for f in files if not f.startswith("."))
        if len(names) > 150000:
            raise ValueError("Select a smaller project folder or initialize Git.")
    return directory, sorted(names), False


class Deferred:
    """Hold a fingerprint after initial filtering. Never serve drifted bytes."""
    def __init__(self, root, data):
        self.root = root
        self.digest = hashlib.sha256(data).digest()

    def read(self, name):
        path = checked_path(self.root, name)
        if not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > MAX_FILE:
            raise ValueError("Deferred path changed. Refresh the project.")
        data = path.read_bytes()
        if hashlib.sha256(data).digest() != self.digest:
            raise ValueError("Deferred content changed. Refresh the project.")
        return data.decode()


class View(Mapping):
    def __init__(self, base, edits):
        self.base, self.edits = base, edits.copy()

    def __iter__(self):
        yield from (p for p in self.base if self.edits.get(p, "") is not None)
        yield from (p for p, value in self.edits.items() if p not in self.base and value is not None)

    def __len__(self):
        return sum(1 for _ in self)

    def __getitem__(self, path):
        if path in self.edits:
            if self.edits[path] is None:
                raise KeyError(path)
            return self.edits[path]
        return self.base[path]


class Snapshot(dict):
    def __getitem__(self, path):
        value = super().__getitem__(path)
        if isinstance(value, Deferred):
            value = value.read(path)
            dict.__setitem__(self, path, value)
        return value

    def get(self, path, default=None):
        return self[path] if path in self else default

    def items(self):
        return ((p, self[p]) for p in self)

    def values(self):
        return (self[p] for p in self)

    def copy(self):
        return dict(self.items())


    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.token = object()

    def modifying(operation):
        def apply(self, *args, **kwargs):
            self.token = object()
            return operation(self, *args, **kwargs)
        return apply

    __setitem__ = modifying(dict.__setitem__)
    __delitem__ = modifying(dict.__delitem__)
    __ior__ = modifying(dict.__ior__)
    clear = modifying(dict.clear)
    update = modifying(dict.update)
    setdefault = modifying(dict.setdefault)
    pop = modifying(dict.pop)
    popitem = modifying(dict.popitem)


class Workspace:
    def __init__(self, root, include_untracked=False, previous=None):
        self.root = Path(root).resolve(strict=True)
        self.lock = threading.RLock()
        self.base, self.edits, self.alerts = Snapshot(), {}, []
        self.moves = {}
        self.sandbox, self.image = "docker", "python:3.12-slim"
        self.skipped = 0
        self.root, names, self.git = project_files(self.root, include_untracked)
        if previous and previous.root != self.root:
            raise ValueError("Project root changed. Restart Cogbot.")
        self._index = previous._index if previous else RepoIndex()
        self.cache = {}
        self.reused = 0
        self.deferred = 0
        total = 0
        for name in names:
            try:
                path = checked_path(self.root, name)
                meta = path.stat()
                if not stat.S_ISREG(meta.st_mode) or meta.st_size > MAX_FILE or meta.st_nlink != 1:
                    raise ValueError("large or nonregular file")
                stamp = (meta.st_dev, meta.st_ino, meta.st_mtime_ns, meta.st_ctime_ns, meta.st_size)
                if previous and name in previous.cache and previous.cache[name][0] == stamp:
                    if total + meta.st_size > MAX_TOTAL:
                        self.deferred += 1
                    self.cache[name] = previous.cache[name]
                    self.alerts.extend(self.cache[name][1])
                    self.base[name] = dict.__getitem__(previous.base, name)
                    self.reused += 1
                    total += meta.st_size
                    continue
                data = path.read_bytes()
                if b"\0" in data or len(data) > MAX_FILE:
                    raise ValueError("binary or large")
                content = data.decode("utf-8")
            except (OSError, ValueError):
                self.skipped += 1
                continue
            alerts = list(findings(name, content))
            self.alerts.extend(alerts)
            if SECRET.search(content):
                self.skipped += 1
                continue
            self.cache[name] = stamp, alerts
            if total + len(data) > MAX_TOTAL or len(data) > 512 * 1024:
                self.base[name] = Deferred(self.root, data)
                self.deferred += 1
            else:
                self.base[name] = content
            total += len(data)

    def files(self):
        if self.deferred and isinstance(self.base, Snapshot):
            return View(self.base, self.edits)
        if not self.edits:
            return self.base.copy()
        return {p: s for p, s in (self.base | self.edits).items() if s is not None}

    def remove(self, name):
        checked_path(self.root, name)
        if name not in self.base or self.edits.get(name, True) is None:
            raise ValueError("Expected an existing source file.")
        self.edits[name] = None

    def index(self):
        with self.lock:
            idx = self._index
            if isinstance(self.base, Snapshot):
                if idx.view == (self.base.token, self.edits):
                    idx.changed = 0
                    return idx
                idx.update(self.files())
                idx.view = self.base.token, self.edits.copy()
                return idx
            return idx.update(self.files())

    def edit(self, path, old, new, *, whole=False):
        checked = checked_path(self.root, path)
        current = self.edits.get(path, self.base.get(path))
        if current is None:
            if not new and not (whole and path in getattr(self, "restore_modes", {})):
                raise ValueError("New files need content for review.")
            for parent in checked.parents:
                if parent == self.root:
                    break
                if parent.exists() and not parent.is_dir():
                    raise ValueError("An ancestor is a file.")
            for existing in self.edits:
                other = existing.casefold()
                key = path.casefold()
                if other == key or other.startswith(key + "/") or key.startswith(other + "/"):
                    raise ValueError("Conflicting proposal.")
            if old or os.path.lexists(checked):
                raise ValueError("Only a new path may be created with an empty old string.")
            updated = new
        elif whole and old == current:
            updated = new
        else:
            if "\r\n" in current and "\n" not in current.replace("\r\n", ""):
                old = old.replace("\r\n", "\n").replace("\n", "\r\n")
                new = new.replace("\r\n", "\n").replace("\n", "\r\n")
            if not old:
                raise ValueError("An existing file needs a non-empty exact match.")
            first = current.find(old)
            second = current.find(old, first + 1)
            if first < 0 or second >= 0:
                if second >= 0:
                    rows = [current.count("\n", 0, offset)+1 for offset in (first, second)]
                    raise ValueError(f"Ambiguous edit near lines {rows}. Include more surrounding code.")
                needle = next((s.strip()[:160] for s in old.splitlines() if s.strip()), "")
                candidates = [s[:240] for s in current.splitlines()[:3000] if s.strip()]
                near = difflib.get_close_matches(needle, candidates, n=1, cutoff=0.55) if needle else []
                raise ValueError(f"No exact match in {path}. Copy the original spacing. "
                                 + (f"Closest line {near[0]!r}" if near else "Use cog_read."))
            updated = current.replace(old, new, 1)
        if SECRET.search(updated) or len(updated.encode()) > MAX_FILE or "\0" in updated:
            raise ValueError("Refused possible credential, oversized or binary edit.")
        if any(c != '\t' and c != '\r' and c != '\n' and not c.isprintable() for c in updated):
            raise ValueError("Review invisible characters manually.")
        if updated == self.base.get(path):
            self.edits.pop(path, None)
        else:
            self.edits[path] = updated
        return "Proposed in memory. Awaiting human review."

    def diff(self):
        for _, lines in self.file_diffs():
            yield from lines

    def file_diffs(self):
        for name, after in sorted(self.edits.items()):
            before = self.base.get(name, "")
            lines = difflib.unified_diff(
                before.splitlines(True), (after or "").splitlines(True),
                "a/" + name if name in self.base else "/dev/null", "b/" + name if after is not None else "/dev/null")
            if after is None and not before:
                lines = ["--- a/" + name + "\n", "+++ /dev/null\n", "-[empty file]\n"]
            yield name, [line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                         for line in lines]

    def validate(self, name):
        path = checked_path(self.root, name)
        if name in self.base:
            if (not path.is_file() or path.stat().st_nlink != 1 or
                    path.stat().st_size > MAX_FILE or path.read_bytes() != self.base[name].encode()):
                raise ValueError(f"{name} changed since it was read. Re-run Cogbot.")
        elif os.path.lexists(path):
            raise ValueError(f"{name} already exists")
        return path

    def apply(self, batch=None):
        # Prepare same-volume replacements and recovery copies before publishing any path.
        for name in self.edits:
            self.validate(name)
        pending, backups, written, temps, folders = {}, {}, [], [], []

        def stage(path, content, mode):
            prefix = f".cogbot-stage-{batch}-" if batch else ".cogbot-stage-"
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=prefix, delete=False) as fp:
                tmp = Path(fp.name)
                temps.append(tmp)
                fp.write(content.encode())
                fp.flush()
                os.fsync(fp.fileno())
            if mode is not None:
                tmp.chmod(mode)
            return tmp

        try:
            for name, content in self.edits.items():
                path = self.validate(name)
                for parent in reversed(path.relative_to(self.root).parents):
                    directory = self.root / parent
                    if not directory.exists():
                        directory.mkdir()
                        folders.append(directory)
                mode = None
                if name in self.base:
                    mode = stat.S_IMODE(path.stat().st_mode) & 0o777
                    backups[name] = stage(path, self.base[name], mode)
                elif name in getattr(self, "restore_modes", {}):
                    mode = self.restore_modes[name] & 0o777
                elif content is not None:
                    sources = [n for n, value in self.edits.items()
                               if value is None and self.base[n] == content]
                    if len(sources) == 1:
                        mode = self.validate(sources[0]).stat().st_mode & 0o777
                pending[name] = None if content is None else stage(path, content, mode)
            for name, tmp in sorted(pending.items(), key=lambda pair: pair[1] is None):
                path = self.validate(name)
                if tmp is None:
                    path.unlink()
                elif name in backups:
                    os.replace(tmp, path)
                else:
                    os.link(tmp, path)
                written.append(name)
                if tmp is not None and name not in backups:
                    tmp.unlink()
        except (OSError, ValueError, KeyboardInterrupt) as exc:
            conflicts = []
            for name in reversed(written):
                try:
                    path = checked_path(self.root, name)
                    if self.edits[name] is None:
                        os.link(backups[name], path)
                        continue
                    if (not path.is_file() or path.stat().st_size > MAX_FILE
                            or path.read_bytes() != self.edits[name].encode()):
                        raise ValueError("Concurrent edit")
                    if name in backups:
                        os.replace(backups[name], path)
                    else:
                        path.unlink()
                except (OSError, ValueError):
                    conflicts.append(name)
            if conflicts:
                raise RuntimeError(f"Apply interrupted. Inspect these files manually: {conflicts}") from exc
            raise ValueError(f"Apply stopped. No changes retained. {exc}") from exc
        finally:
            for tmp in temps:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
            for folder in reversed(folders):
                try:
                    folder.rmdir()
                except OSError:
                    pass
        for name in self.edits:
            self.cache.pop(name, None)
        for name, content in self.edits.items():
            if content is None:
                self.base.pop(name, None)
            else:
                self.base[name] = content
        self.edits.clear()
        self.moves = {}
        return written
