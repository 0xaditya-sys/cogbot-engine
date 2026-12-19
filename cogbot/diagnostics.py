"""Map compiler diagnostics to the current overlay without opening reported paths."""
from dataclasses import dataclass
import re

from .workspace import SECRET

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
FRAME = re.compile(r'File "([^"\n]{1,512})", line (\d{1,7})\b')
LOCATION = re.compile(
    r"^(?:(?:-->|:::|at )\s*)?(.{1,512}?\.[A-Za-z0-9]{1,10})"
    r"(?::(\d{1,7})(?::(\d{1,7}))?|\((\d{1,7})(?:,(\d{1,7}))?\))"
    r"(?::|\s|$)(.*)$")
CODE = re.compile(r"\b(?:(?:TS|CS)\d{3,6}|E\d{4}|[A-Z]\d{4}|[A-Za-z]+Error)\b")
SYMBOL = re.compile(r"""(?:undefined:\s*|(?:name|function|identifier|member|attribute|property|symbol)\s+['"\x60])([A-Za-z_]\w{1,70})""", re.I)


@dataclass(frozen=True)
class Diagnostic:
    path: str
    line: int
    column: int
    code: str
    message: str


def parse(work, output):
    if SECRET.search(output):
        return []
    files = work.files()
    result, seen = [], set()
    rust = ""
    for raw in ANSI.sub("", output[-8000:]).splitlines():
        line = raw.strip()[:1200]
        if line.startswith(("error[", "error:", "warning:")):
            rust = line
            continue
        frame = FRAME.search(line)
        if frame:
            path, row = frame.groups()
            column, message = 0, "Python traceback"
        else:
            location = LOCATION.match(line)
            if not location:
                continue
            path, a, b, c, d, message = location.groups()
            row, column = a or c, int(b or d or 0)
            if line.startswith(("-->", ":::")):
                message = rust or message
            rust = ""
        path = path.replace("\\", "/").removeprefix("file://").removeprefix("/work/").removeprefix("./")
        row = int(row)
        if path not in files or not 1 <= row <= files[path].count("\n")+1:
            continue
        code = CODE.search(message)
        key = (path, row, column, code[0] if code else "")
        if key not in seen:
            result.append(Diagnostic(*key, message.strip()[:240]))
            seen.add(key)
        if len(result) == 24:
            break
    return result


def context(work, output):
    """Include the failing call plus a bounded definition or import when identifiable."""
    diagnostics = parse(work, output)
    if not diagnostics:
        return ""
    idx = work.index()
    parts, seen = [], set()

    def add(path, row, label):
        if (path, row) in seen or len(parts) >= 6:
            return
        lines = idx.rows[path][0].splitlines()
        if row > len(lines):
            return
        start = max(0, row-4)
        excerpt = "\n".join(f"{i+1}|{lines[i][:200]}" for i in range(start, min(row+3, len(lines))))
        parts.append(f"{path} lines {start+1} onward · {label}\n{excerpt[:850]}")
        seen.add((path, row))

    for issue in diagnostics[-4:]:
        add(issue.path, issue.line, f"{issue.line}:{issue.column} {issue.message}")
    for issue in reversed(diagnostics[-4:]):
        calls = idx.calls()
        missing = SYMBOL.search(issue.message)
        if missing:
            hits = calls.lookup(missing[1])
            if len(hits) == 1:
                add(hits[0].path, hits[0].line, "Possible definition. Verify the import.")
        unit = idx.units[issue.path]
        for scope, expr, row in unit.calls:
            if row == issue.line:
                target = calls.resolve(idx.dependencies(), issue.path, unit, scope, expr)
                if target:
                    add(target.path, target.line, "Called definition. Compare signature and argument types.")
        if len(parts) >= 6:
            break
    return "\n\n".join(parts)[:4800]


def fingerprint(work, output):
    items = parse(work, output)
    return tuple((d.path, d.line, d.code or d.message) for d in items) or output[-1000:]
