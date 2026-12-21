"""Select exact groups from a proposal. No patch text is accepted from a client."""
import ast
import re

from . import contracts, sessions
from .workspace import safe_display

HEADER = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def describe(work):
    files = []
    number = 0
    for path, diff in work.file_diffs():
        lines = diff[2:]
        groups = []
        for index, line in enumerate(lines):
            match = HEADER.match(line)
            if match:
                old, removed, new, added = map(int, match.groups("1"))
                number += 1
                groups.append(dict(id=number, line=index, old=old, removed=removed, new=new, added=added))
        if not groups:  # An empty file deletion has no unified diff header.
            number += 1
            groups.append(dict(id=number, line=0, old=0, removed=0, new=0, added=0))
        files.append(dict(path=path, created=path not in work.base, removed=work.edits[path] is None,
                          lines=lines, hunks=groups))
    return files


def fingerprint(work):
    return tuple((path, sessions.digest(work.base.get(path)), sessions.digest(value))
                 for path, value in sorted(work.edits.items()))


def subset(work, files, selected, keep):
    if not isinstance(selected, list) or not selected or any(type(n) is not int for n in selected):
        raise ValueError("Select one or more numbered hunks.")
    numbers = set(selected)
    all_ids = {h["id"] for f in files for h in f["hunks"]}
    if len(numbers) != len(selected) or not numbers <= all_ids:
        raise ValueError("Invalid or repeated hunk number. Review the current proposal.")
    wanted = numbers if keep else all_ids - numbers
    if wanted == all_ids:
        raise ValueError("All changes are already included.")
    result = {}
    for file in files:
        path = file["path"]
        groups = file["hunks"]
        chosen = [h for h in groups if h["id"] in wanted]
        if not chosen:
            continue
        if len(chosen) == len(groups):
            result[path] = work.edits[path]
            continue
        # Context belongs to the original snapshot. Use the original and proposed
        # strings directly to preserve whitespace, CRLF and unterminated lines.
        original = work.base[path].splitlines(True)
        proposed = work.edits[path].splitlines(True)
        for h in reversed(chosen):
            i = h["old"] - int(h["removed"] > 0)
            j = h["new"] - int(h["added"] > 0)
            original[i:i+h["removed"]] = proposed[j:j+h["added"]]
        value = "".join(original)
        if value != work.base[path]:
            result[path] = value
    return result


def validate(work, candidate):
    """Reject newly broken contracts and imports of omitted additions atomically."""
    if not candidate:
        return
    previous = work.edits
    additions = {p for p in previous if p not in work.base}
    removals = {p for p, value in previous.items() if value is None}
    # Older snapshots have no move metadata. Infer a pair only when the
    # removed and added content match and the destination is unique.
    for source in removals:
        destination = getattr(work, "moves", {}).get(source)
        if destination not in additions:
            matches = [p for p in additions if work.base[source] == previous[p]]
            destination = matches[0] if len(matches) == 1 else None
        if destination and (source in candidate) != (destination in candidate):
            raise ValueError(f"Keep or reject both sides of the possible move from {source} to {destination}.")
    baseline = set(contracts.findings(work))
    omitted = additions - candidate.keys()
    # A module supplied only by the full proposal isn't in the base graph.
    try:
        if omitted:
            work.edits = {**candidate, **{p: previous[p] for p in omitted}}
            graph = work.index().dependencies()
            for path in sorted(omitted):
                callers = sorted(set(graph.reverse.get(path, ())) & candidate.keys())
                if callers:
                    raise ValueError(f"{callers[0]} still requires {path}. Keep the related changes together.")
        work.edits = {}
        for path, value in candidate.items():
            work.validate(path)
            if value is None:
                work.remove(path)
            else:
                if path.endswith((".py", ".pyi")) and value != previous[path]:
                    try:
                        ast.parse(value)
                    except (SyntaxError, ValueError, RecursionError) as error:
                        raise ValueError(f"Selection breaks Python syntax in {path}.") from error
                work.edit(path, work.base.get(path, ""), value, whole=True)
        for problem in contracts.findings(work):
            if problem not in baseline:
                raise ValueError("Selection breaks a dependency. " + problem)
    finally:
        work.edits = previous


class Review:
    def __init__(self):
        self.reset()

    def reset(self):
        self.work = self.current = self.listed = None
        self.past, self.future = [], []

    def sync(self, work):
        mark = fingerprint(work)
        if self.work is not work or self.current != mark:
            self.reset()
            self.work, self.current = work, mark
        return dict(undo=bool(self.past), redo=bool(self.future))

    def show(self, work):
        self.sync(work)
        self.listed = self.current
        for file in describe(work):
            print(safe_display(file["path"]))
            labels = {h["line"]: h["id"] for h in file["hunks"]}
            for index, line in enumerate(file["lines"]):
                prefix = f'[{labels[index]}] ' if index in labels else "    "
                print(prefix + safe_display(line.rstrip("\n")))
        print("Use /keep 1 3 or /reject 2 to revise this proposal." if work.edits else "No pending changes.")

    def change(self, work, action, ids=None, *, cli=False):
        self.sync(work)
        if action in ("keep", "reject"):
            if cli and self.listed != self.current:
                raise ValueError("Run /hunks before selecting from the current proposal.")
            candidate = subset(work, describe(work), ids, action == "keep")
            validate(work, candidate)
            self.future.clear()
            self.past.append(work.edits.copy())
            # Bound history by both action count and total text.
            while len(self.past) > 20 or (len(self.past) > 1 and sum(
                    len(v or "") for batch in self.past for v in batch.values()) > 8*1024*1024):
                self.past.pop(0)
        elif action in ("undo", "redo"):
            source, target = (self.past, self.future) if action == "undo" else (self.future, self.past)
            if not source:
                raise ValueError("No review decision to " + action + ".")
            for path in source[-1]:
                work.validate(path)
            candidate = source.pop()
            target.append(work.edits.copy())
        else:
            raise ValueError("Unknown review action.")
        work.edits = candidate
        self.current = fingerprint(work)
        self.listed = None
