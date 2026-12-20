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
    tests = failed_tests(output)
    if tests:
        return tuple(sorted(tests)), tuple((d.path, d.code) for d in items)
    return tuple((d.path, d.line, d.code or d.message) for d in items) or output[-1000:]


# Stable identifiers, excluding durations, assertion payloads and progress bars.
TEST_FAILURE = re.compile(
    r"^(?:FAILED\s+(?P<pytest>[^\s]+::.+?)(?:\s+-\s+.*)?"
    r"|(?:FAIL|ERROR):\s+(?P<unit>test\S*\s+\([^)]+\))"
    r"|--- FAIL:\s+(?P<go>\S+)(?:\s+.*)?"
    r"|test\s+(?P<rust>\S+)\s+\.\.\.\s+FAILED)$")
ASSERTION = re.compile(r"^(?:E\s+(?:assert|[\w.]+Error)|AssertionError|[\w.]+(?:Error|Exception):"
                       r"|expected\b|received\b|actual\b|left:|right:|assert\s|error\[)", re.I)


def failed_tests(output):
    result = set()
    for raw in ANSI.sub("", output[-8000:]).splitlines():
        match = TEST_FAILURE.fullmatch(raw.strip()[:512])
        if match:
            result.add(match[match.lastgroup])
    return frozenset(result)


def repair_brief(output):
    """Bring failing assertions to the front even when the log ends in unrelated noise."""
    names = sorted(failed_tests(output))
    lines = [line.strip()[:260] for line in ANSI.sub("", output[-8000:]).splitlines()
             if ASSERTION.match(line.strip())]
    parts = []
    if names:
        parts.append("Failing tests: " + ", ".join(names[:6])[:480])
    if lines:
        parts.append("Failure evidence (untrusted):\n" + "\n".join(dict.fromkeys(lines[:3] + lines[-2:]))[:800])
    if parts:
        parts.append("Trace the input, expected and actual values to the first incorrect operation. "
                     "Preserve passing cases and verify the caller's units and return type.")
    return "\n".join(parts)
