"""Resolve static call sites within visible modules and walk impact paths."""
from collections import defaultdict, deque
from dataclasses import dataclass
import json
import posixpath
import re


def ts_paths(rows):
    rules = {}
    for path, (text, _, _) in rows.items():
        if posixpath.basename(path) not in ("tsconfig.json", "jsconfig.json"):
            continue
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            continue
        opts = data.get("compilerOptions") if isinstance(data, dict) else None
        if not isinstance(opts, dict) or not isinstance(opts.get("paths"), dict):
            continue
        base = opts.get("baseUrl", ".")
        if not isinstance(base, str):
            continue
        folder = posixpath.dirname(path)
        mappings = []
        for alias, targets in list(opts["paths"].items())[:128]:
            if not isinstance(targets, list):
                continue
            for target in targets[:8]:
                if isinstance(target, str):
                    mappings.append((alias, posixpath.join(folder, base, target)))
        rules[folder] = mappings
    return rules


def mapped(path, spec, rules):
    folder = posixpath.dirname(path)
    while folder not in rules and folder:
        folder = posixpath.dirname(folder)
    for key, target in rules.get(folder, ()):
        left, star, right = key.partition("*")
        if not star and spec == key:
            yield posixpath.normpath(target)
        if star and spec.startswith(left) and spec.endswith(right):
            piece = spec[len(left):len(spec)-len(right)]
            yield posixpath.normpath(target.replace("*", piece))


def rust_modules(path, source):
    folder = posixpath.dirname(path)
    prefix = folder + "/" if folder else ""
    root = prefix.split("src/")[0] + "src" if "src/" in prefix else ""
    for match in re.finditer(r"\b(?:mod|use)\s+((?:\w+::)*\w+)", source):
        parts = match[1].split("::")
        anchor = folder
        if parts[0] == "crate":
            anchor = root
            parts.pop(0)
        while parts and parts[0] in ("super", "self"):
            if parts.pop(0) == "super":
                anchor = posixpath.dirname(anchor)
        if parts:
            yield posixpath.join(anchor, *parts)
            if len(parts) > 1:
                yield posixpath.join(anchor, *parts[:-1])
    for name in re.findall(r"\bcrate::(\w+)::", source):
        yield posixpath.join(root, name)


def go_edges(rows, units):
    folders = defaultdict(set)
    modules = {}
    for path, (source, _, _) in rows.items():
        folder = posixpath.dirname(path)
        if path.endswith(".go"):
            folders[folder].add(path)
        if posixpath.basename(path) == "go.mod":
            match = re.search(r"(?m)^module\s+(\S+)", source)
            if match:
                modules[match[1]] = folder
    result = defaultdict(set)
    for group in folders.values():
        owners = defaultdict(set)
        for p in group:
            for name, _ in rows[p][1]:
                owners[name].add(p)
        for p in group:
            for _, call, _ in units[p].calls:
                result[p].update(owners.get(call, ()))
            for spec in units[p].modules:
                for name, folder in modules.items():
                    if spec.startswith(name + "/"):
                        result[p].update(folders.get(posixpath.join(folder, spec[len(name)+1:]), ()))
    return result


@dataclass(frozen=True, order=True)
class Site:
    path: str
    name: str
    line: int


def walk(start, edges, depth=3, limit=80):
    queue = deque([(start,)])
    seen = {start}
    while queue:
        chain = queue.popleft()
        if len(chain) > depth:
            continue
        for nxt in sorted(edges.get(chain[-1], ())):
            if nxt in seen:
                continue
            seen.add(nxt)
            yield (*chain, nxt)
            if len(seen) >= limit:
                return
            queue.append((*chain, nxt))


class Calls:
    def __init__(self, units, graph):
        self.out = defaultdict(set)
        self.incoming = defaultdict(set)
        self.sites = defaultdict(list)
        self.definitions = defaultdict(list)
        self.by_name = defaultdict(list)
        for path, unit in units.items():
            for item in unit.defs:
                site = Site(path, item.name, item.first)
                self.definitions[path, item.leaf].append(site)
                self.by_name[item.leaf].append(site)
        for path, unit in units.items():
            for scope, expr, line in unit.calls:
                target = self.resolve(graph, path, unit, scope, expr)
                if not target:
                    continue
                parent = self.definitions.get((path, scope.split(".")[-1]), ())
                caller = next((s for s in parent if s.name == scope), Site(path, "<module>", 1))
                self.sites[target].append(Site(path, scope or "<module>", line))
                self.out[caller].add(target)
                self.incoming[target].add(caller)

    def resolve(self, graph, path, unit, scope, expr):
        names = expr.split(".")
        leaf = unit.aliases.get(names[-1], names[-1]).rsplit(".", 1)[-1]
        local = self.definitions.get((path, leaf), ())
        if len(names) == 1 and local:
            return local[0] if len(local) == 1 else None
        if len(names) > 1:
            owner = scope.rpartition(".")[0] if names[0] in ("self", "this", "cls") else names[-2]
            methods = [s for s in local if s.name == owner + "." + leaf]
            if len(methods) == 1:
                return methods[0]
        # Resolve namespace imports before considering re-exports. Never bind by global name alone.
        targets = graph.forward.get(path, ())
        origin = unit.origins.get(names[0])
        if origin:
            named = {p for p in targets if ("/" + posixpath.splitext(p)[0].removesuffix("/__init__")
                                          .removesuffix("/index")).endswith("/" + origin)}
            if named:
                targets = named
        if len(names) > 1:
            prefix = unit.aliases.get(names[-2], names[-2]).split(".")[-1]
            named = {p for p in targets if posixpath.basename(p).split(".")[0] == prefix}
            if named:
                targets = named
        hits = {s for p in targets for s in self.definitions.get((p, leaf), ())}
        if not hits and (names[0] in unit.aliases or len(names) > 1):
            hits = {s for p in sorted(targets)[:32] for q in graph.forward.get(p, ())
                    for s in self.definitions.get((q, leaf), ())}
        return next(iter(hits)) if len(hits) == 1 else None

    def lookup(self, query):
        path, _, name = query.rpartition(":")
        matches = self.by_name.get(name.split(".")[-1], ())
        return sorted(s for s in matches if (not path or s.path == path)
                      and ("." not in name or name == s.name))

    def trace(self, query):
        matches = self.lookup(query)
        if not matches:
            return "No indexed definition. Try /find or /index."
        if len(matches) > 1:
            return "Multiple definitions. Specify path:symbol.\n" + "\n".join(
                f"{s.path}:{s.name} (line {s.line})" for s in matches[:20])
        start = matches[0]
        show = lambda s: f"{s.path}:{s.line} {s.name}"
        lines = ["Definition  " + show(start)]
        for site in sorted(self.sites[start])[:12]:
            lines.append("Call site  " + show(site))
        for label, graph in (("Caller", self.incoming), ("Calls", self.out)):
            for chain in walk(start, graph, limit=14):
                lines.append(label + "  " + " → ".join(map(show, chain[1:])))
        return "\n".join(lines)[:4600]
