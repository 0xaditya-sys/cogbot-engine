"""Incremental, static Python and JS/TS import relationships. No project imports."""
import ast
from collections import defaultdict
from pathlib import PurePosixPath
import posixpath
import re

JS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
RELATIVE = re.compile(r"""(?:\bfrom\s+|\bimport\s*(?:\(\s*)?|\brequire\s*\(\s*)['"](\.\.?/[^'"\n]+)['"]""")
TEST = re.compile(r"(^|/)(__tests__|tests?|spec)/|(^|/)(test_|conftest\.)|(?:_test|\.test|\.spec)\.", re.I)


def test_path(path):
    return bool(TEST.search(path))


def imports(path, source):
    folder, ext = posixpath.dirname(path), PurePosixPath(path).suffix
    if ext in JS:
        for match in RELATIVE.finditer(source):
            name = posixpath.normpath(posixpath.join(folder, match[1]))
            if not name.startswith("../"):
                yield name
        return
    if ext not in (".py", ".pyi") or "import" not in source:
        return
    try:
        module = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            for symbol in node.names:
                yield symbol.name.replace(".", "/")
        if isinstance(node, ast.ImportFrom):
            base = (node.module or "").replace(".", "/")
            if node.level:
                parent = folder.split("/") if folder else []
                if node.level > len(parent) + 1:
                    continue
                base = "/".join(parent[:len(parent)-node.level+1] + ([base] if base else []))
            if base:
                yield base
            for symbol in node.names:
                if symbol.name != "*":
                    yield posixpath.join(base, symbol.name)


class Graph:
    def __init__(self):
        self.specs = {}
        self.forward = {}
        self.reverse = defaultdict(set)
        self.dirty = True

    def invalidate(self, path):
        self.specs.pop(path, None)
        self.dirty = True

    def build(self, rows):
        if not self.dirty:
            return self
        aliases = {}
        # Prefer an exact local module to its package initializer.
        for path in sorted(rows):
            stem, ext = posixpath.splitext(path)
            if ext in JS:
                aliases.setdefault(stem, path)
                if stem.endswith("/index"):
                    aliases.setdefault(stem[:-6], path)
                if ext in (".ts", ".tsx"):
                    aliases.setdefault(stem + ".js", path)
            elif ext in (".py", ".pyi"):
                key = stem.removesuffix("/__init__")
                aliases.setdefault(key, path)
                if key.startswith("src/"):
                    aliases.setdefault(key[4:], path)
        self.reverse.clear()
        self.forward.clear()
        for path, (source, _, _) in rows.items():
            if path not in self.specs:
                from itertools import islice
                self.specs[path] = tuple(islice(imports(path, source), 256))
            deps = {q if q in rows else aliases.get(q) for q in self.specs[path]}
            self.forward[path] = deps - {None, path}
            for dep in self.forward[path]:
                self.reverse[dep].add(path)
        self.dirty = False
        return self

    def neighbors(self, path):
        if path not in self.forward:
            raise ValueError("Use an indexed project path.")
        callers = self.reverse[path]
        tests = {p for p in callers if test_path(p)}
        return {"Tests": sorted(tests), "Imported by": sorted(callers - tests),
                "Imports": sorted(self.forward[path])}

    def describe(self, path, limit=12):
        groups = self.neighbors(path)
        return "\n".join(f"{k} ({len(v)})  " + (", ".join(v[:limit]) or "—") for k, v in groups.items())
