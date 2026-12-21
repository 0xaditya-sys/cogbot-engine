"""Snapshot-only import and transitive dependency relationships."""
import ast
from collections import defaultdict
from itertools import islice
from pathlib import PurePosixPath
import posixpath
import re

from . import links

JS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
RELATIVE = re.compile(r"""(?:\bfrom\s+|\bimport\s*(?:\(\s*)?|\brequire\s*\(\s*)['"](\.\.?/[^'"\n]+)['"]""")
TEST = re.compile(r"(^|/)(__tests__|tests?|spec)/|(^|/)(test_|test\.|conftest\.)|(?:_test|\.test|\.spec)\.", re.I)


def test_path(path):
    return bool(TEST.search(path))


def imports(path, source):
    folder, ext = posixpath.dirname(path), PurePosixPath(path).suffix
    if ext == ".rs":
        yield from links.rust_modules(path, source)
        return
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

    def build(self, rows, units):
        if not self.dirty:
            return self
        aliases = {}
        rules = links.ts_paths(rows)
        go = links.go_edges(rows, units)
        # Prefer an exact local module to its package initializer.
        for path in sorted(rows):
            stem, ext = posixpath.splitext(path)
            if ext in JS:
                aliases.setdefault(stem, path)
                if stem.endswith("/index"):
                    aliases.setdefault(stem[:-6], path)
                if ext in (".ts", ".tsx"):
                    aliases.setdefault(stem + ".js", path)
            elif ext == ".rs":
                aliases.setdefault(stem.removesuffix("/mod"), path)
            elif ext in (".py", ".pyi"):
                key = stem.removesuffix("/__init__")
                aliases.setdefault(key, path)
                if key.startswith("src/"):
                    aliases.setdefault(key[4:], path)
        from .boundaries import extra_edges
        spans = extra_edges(rows, aliases)
        self.reverse.clear()
        self.forward.clear()
        for path, (source, _, _) in rows.items():
            if path not in self.specs:
                self.specs[path] = tuple(islice(imports(path, source), 256))
            deps = {q if q in rows else aliases.get(q) for q in self.specs[path]}
            if path.endswith(JS):
                specs = units[path].modules
                if rules and not specs:
                    specs = set(re.findall(r"""(?:from|import)\s*['"]([^'"]+)['"]""", source))
                for spec in specs:
                    for q in links.mapped(path, spec, rules):
                        candidate = q if q in rows else aliases.get(q)
                        if candidate:
                            deps.add(candidate)
                            break
            deps.update(go.get(path, ()))
            deps.update(spans.get(path, ()))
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
        indirect = [chain for chain in links.walk(path, self.reverse) if len(chain) > 2]
        if indirect:
            groups["Indirect tests"] = [p[-1] for p in indirect if test_path(p[-1])]
            groups["Indirect importers"] = [p[-1] for p in indirect if not test_path(p[-1])]
        return "\n".join(f"{k} ({len(v)})  " + (", ".join(v[:limit]) or "—") for k, v in groups.items())
