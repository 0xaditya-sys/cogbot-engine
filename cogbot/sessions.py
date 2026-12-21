"""Project-scoped checkpoints of conversational text and unapproved file proposals."""
from datetime import datetime
import hashlib
import json
import os
import re
import secrets
import tempfile

from .native import profile
from .providers import PROVIDERS
from .workspace import SECRET

ID = re.compile(r"[0-9a-f]{12}")
LIMIT = 4 * 1024 * 1024


def digest(text):
    return None if text is None else hashlib.sha256(text.encode()).hexdigest()


def connection(opts):
    return [opts.provider, opts.model, opts.port, opts.include_untracked]


def folder(work):
    home = profile(work.root)
    return home.parent.parent / "sessions" / home.name


def path(work, key):
    if not ID.fullmatch(key):
        raise ValueError("Use the 12-character ID from /sessions.")
    return folder(work) / (key + ".json")


def entries(work):
    items = [(file.stat().st_mtime_ns, file.stem) for file in folder(work).glob("*.json")
             if ID.fullmatch(file.stem) and file.is_file() and not file.is_symlink()]
    return sorted(items, reverse=True)


def listing(work):
    result = []
    for stamp, key in entries(work)[:30]:
        when = datetime.fromtimestamp(stamp / 1e9).strftime("%Y-%m-%d %H:%M")
        try:
            data = load(work, key)
            provider, model, port, untracked = data["connection"]
            scope = (f" port {port}" if port else "") + (" +untracked" if untracked else "")
            result.append(f"{key}   {when}   {provider}/{model}{scope}   {len(data['messages']) // 2} turns   "
                          f"{len(data['pending'])} pending")
        except (ValueError, OSError, TypeError, KeyError):
            result.append(f"{key}   unreadable")
    return "\n".join(result) or "No saved sessions for this project."


def sensitive(data, opts):
    values = list(opts.keys.session.values())
    env = PROVIDERS[opts.provider][1]
    if env:
        active, _ = opts.keys.get(opts.provider, env)
        values.append(active)
    # Scan original strings so escaping quotes during JSON encoding cannot hide a secret.
    def strings(item):
        if isinstance(item, str):
            yield item
        elif isinstance(item, list):
            for value in item:
                yield from strings(value)
        elif isinstance(item, dict):
            for key, value in item.items():
                yield key
                yield from strings(value)

    return any(SECRET.search(text) or any(v and v in text for v in values) for text in strings(data))


def save(work, opts, key, messages):
    key = key or secrets.token_hex(6)
    target = path(work, key)
    data = {"version": 1, "project": folder(work).name, "connection": connection(opts),
            "mode": opts.mode, "messages": messages,
            "pending": {p: [digest(work.base.get(p)), text] for p, text in work.edits.items()}}
    if sensitive(data, opts):
        raise ValueError("Possible secret detected.")
    payload = json.dumps(data, ensure_ascii=False).encode()
    if len(payload) > LIMIT:
        raise ValueError("Session exceeds 4 MiB.")
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as file:
            tmp = file.name
            file.write(payload)
        os.replace(tmp, target)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
    return key


def load(work, key):
    target = path(work, key)
    if target.is_symlink() or not target.is_file() or target.stat().st_size > LIMIT:
        raise ValueError("Missing or invalid project session.")
    data = json.loads(target.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or data.get("version") != 1 or data.get("project") != folder(work).name
            or data.get("mode") not in ("plan", "code", "review")
            or not isinstance(data.get("connection"), list) or len(data["connection"]) != 4
            or not isinstance(data.get("pending"), dict) or not isinstance(data.get("messages"), list)):
        raise ValueError("Invalid session.")
    return data


def restore(work, opts, key):
    if work.edits:
        raise ValueError("Use /apply or /discard first.")
    if key == "latest":
        items = entries(work)
        if not items:
            raise ValueError("No saved sessions for this project.")
        key = items[0][1]
    data = load(work, key)
    if data["connection"] != connection(opts):
        raise ValueError("Use the same provider, model, local port and file scope as the saved session. See /sessions.")
    messages = data["messages"]
    if (not messages or len(messages) % 2 or len(messages) > 64
            or any(not isinstance(m, dict) or set(m) != {"role", "content"}
                   or m["role"] != ("assistant" if i % 2 else "user") or not isinstance(m["content"], str)
                   for i, m in enumerate(messages)) or sensitive(data, opts)):
        raise ValueError("Invalid or sensitive session content.")
    try:
        for name, pair in data["pending"].items():
            if not isinstance(pair, list) or len(pair) != 2 or (pair[1] is not None and not isinstance(pair[1], str)):
                raise ValueError("Invalid saved proposal.")
            current = work.base.get(name)
            if digest(current) != pair[0]:
                raise ValueError(f"Cannot restore stale edits for {name}. Original checkpoint retained.")
            if pair[1] is None:
                work.remove(name)
            else:
                work.edit(name, current or "", pair[1], whole=True)
            work.validate(name)
    except BaseException:
        work.edits.clear()
        raise
    return key, data["mode"], messages
