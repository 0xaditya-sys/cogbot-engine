"""Evidence for package and HTTP boundaries. Limit matches to static, unique owners."""
from collections import defaultdict
import json
import posixpath as pp
import re

ROUTE = re.compile(r"""(?m)^\s*(?:@\w+|app|router|server)\.(get|put|post|patch|delete)\(\s*["'](/[\w./-]*)["']""")
CLIENT = re.compile(r"""\b(?:axios\.(get|put|post|patch|delete)|fetch)\(\s*["'](/[\w./-]*)(?:\?[^'"]*)?["']([^)]{0,300})""")
PACKAGE = re.compile(r"""(?:\bfrom\s+|\bimport\s*(?:\(\s*)?|\brequire\s*\(\s*)["']([^.'"\n][^'"\n]*)["']""")
FRONT = (".ts", ".js", ".jsx", ".tsx", ".mjs", ".cjs")


def endpoints(files):
    servers, clients = defaultdict(set), defaultdict(set)
    for p, text in files:
        if p.endswith((".py", *FRONT)):
            for verb, route in ROUTE.findall(text):
                servers[verb, route].add(p)
        if p.endswith(FRONT):
            for verb, route, args in CLIENT.findall(text):
                if not verb:
                    method = re.search(r"""method\s*:\s*["'](\w+)["']""", args)
                    if args.strip() and not method:
                        continue
                    verb = method[1].lower() if method else "get"
                clients[verb, route].add(p)
    return servers, clients


def extra_edges(rows, aliases):
    servers, clients = endpoints((p, row[0]) for p, row in rows.items())
    links = defaultdict(set)
    for route, owners in servers.items():
        if len(owners) == 1:
            for caller in clients.get(route, ()):
                links[caller].update(owners)
    packages = defaultdict(set)
    for p, (text, _, _) in rows.items():
        if pp.basename(p) != "package.json":
            continue
        try:
            data = json.loads(text)
            name, folder = data.get("name"), pp.dirname(p)
            if isinstance(name, str) and name:
                packages[name].add(folder)
                for key in ("source", "module", "main"):
                    entry = data.get(key)
                    if isinstance(entry, str):
                        target = pp.normpath(pp.join(folder, entry))
                        if target in rows:
                            links[p].add(target)
        except (ValueError, TypeError, RecursionError, AttributeError):
            pass
    if packages:
        for p, (text, _, _) in rows.items():
            if not p.endswith(FRONT):
                continue
            for spec in PACKAGE.findall(text):
                parts = spec.split("/")
                n = 2 if spec.startswith("@") else 1
                roots = packages.get("/".join(parts[:n]), ())
                if len(roots) != 1:
                    continue
                folder = next(iter(roots))
                links[p].add(pp.join(folder, "package.json"))
                tail = "/".join(parts[n:]) or "index"
                for rel in (tail, "src/" + tail):
                    key = pp.join(folder, rel)
                    dest = key if key in rows else aliases.get(key)
                    if dest:
                        links[p].add(dest)
                        break
    from .impact import schema_edges
    for client, provider in schema_edges(rows):
        links[client].add(provider)
    return links


def broken_routes(work):
    if not any(p.endswith((".py", *FRONT)) for p in work.edits):
        return []
    before, _ = endpoints(work.base.items())
    after, clients = endpoints(work.files().items())
    return [f"{client} calls removed endpoint {verb.upper()} {route}"
            for verb, route in sorted(before.keys() - after.keys())
            for client in sorted(clients.get((verb, route), ()))][:12]
