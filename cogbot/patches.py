"""Strict unified diff parser. No subprocesses, fuzzy matching or implicit writes."""
import re

HEADER = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?")
EOF = r"\ No newline at end of file"


def stage(work, patch):
    if not isinstance(patch, str) or len(patch) > 1_500_000:
        raise ValueError("Invalid or oversized patch.")
    lines = patch.split("\n")
    crlf = {i for i, line in enumerate(lines) if line.endswith("\r")}
    for i in crlf:
        lines[i] = lines[i][:-1]
    if lines and not lines[-1]:
        lines.pop()
    before = work.edits.copy()
    try:
        paths = parse(work, lines, crlf)
        if not paths:
            raise ValueError("Expected a unified diff with --- and +++ headers.")
    except BaseException:
        work.edits = before
        raise
    return "Proposed for review: " + ", ".join(paths)


def parse(work, lines, crlf):
    pos, paths = 0, []
    while pos < len(lines):
        if lines[pos].startswith("diff --git "):
            pos += 1
            if pos < len(lines) and lines[pos].startswith("index "):
                pos += 1
        if (pos + 1 >= len(lines) or not lines[pos].startswith("--- ")
                or not lines[pos + 1].startswith("+++ b/")):
            raise ValueError("Expected --- a/path or --- /dev/null and +++ b/path.")
        old_path, name = lines[pos][4:], lines[pos + 1][6:]
        new = old_path == "/dev/null"
        if name in paths or (not new and old_path != "a/" + name):
            raise ValueError("Duplicate file, rename or unsupported header.")
        old = work.edits.get(name, work.base.get(name))
        if new != (old is None):
            raise ValueError(f"Check whether {name} exists in the snapshot.")
        old = old or ""
        newline = "\r\n" if "\r\n" in old else "\n"
        has_ending = "\n" in old
        source = old.splitlines(keepends=True)
        pos += 2
        cursor, output, hunks = 0, [], 0
        while pos < len(lines) and lines[pos].startswith("@@"):
            header = HEADER.fullmatch(lines[pos])
            if not header:
                raise ValueError("Invalid @@ hunk header.")
            a, n, b, m = (int(x) if x is not None else 1 for x in header.groups())
            offset = a - bool(n)
            if not cursor <= offset <= len(source):
                raise ValueError("Hunk overlaps or starts outside the file.")
            output.extend(source[cursor:offset])
            if b - bool(m) != len(output):
                raise ValueError("Incorrect target line number.")
            cursor, pos, hunks = offset, pos + 1, hunks + 1
            while n or m:
                if pos >= len(lines) or not lines[pos] or lines[pos][0] not in " +-":
                    raise ValueError("Incomplete hunk.")
                prefix, text = lines[pos][0], lines[pos][1:]
                pos += 1
                # An empty or single unterminated file has no established EOL.
                ending = "\r\n" if not has_ending and pos - 1 in crlf else newline
                if pos < len(lines) and lines[pos] == EOF:
                    ending = ""
                    pos += 1
                if prefix != "+":
                    if not n or cursor >= len(source) or source[cursor].replace("\r\n", "\n") != text + ("\n" if ending else ""):
                        raise ValueError(f"Context mismatch in {name} at line {cursor+1}. Read the file again.")
                    cursor += 1
                    n -= 1
                if prefix != "-":
                    if not m:
                        raise ValueError("Incorrect hunk line counts.")
                    output.append(source[cursor-1] if prefix == " " else text + ending)
                    m -= 1
        output.extend(source[cursor:])
        if not hunks or any(not line.endswith("\n") for line in output[:-1]):
            raise ValueError("Missing hunk or misplaced end-of-file marker.")
        updated = "".join(output)
        if updated == old:
            raise ValueError("Patch has no effect.")
        work.edit(name, old, updated, whole=True)
        paths.append(name)
    return paths
