"""Bounded, incremental local path and declaration index."""
from collections import defaultdict
import heapq
from pathlib import PurePosixPath
import re
from .catalog import Catalog
from .dependencies import Graph
from . import syntax, links, meaning

DECL = re.compile(
    r"^[ \t]*(?:(?:export|default|async|public|private|protected|static|abstract|pub|final|declare)\s+)*"
    r"(?:class|def|function|interface|enum|type|struct|trait|fn|func|const|let|var|module|record)"
    r"[ \t]+(?:\([^()\n]*\)[ \t]+)?([a-zA-Z_$][\w$]*)", re.M)
WORD = re.compile(r"[a-zA-Z0-9]+")
CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
STOP = {"and", "the", "for", "with", "from", "fix", "add", "how", "why", "where", "this", "what", "does"}


def terms(text):
    return {part.lower() for token in WORD.findall(text) for part in [token, *CAMEL.split(token)]
            if part.lower() not in STOP}


def declarations(text):
    last, line = 0, 1
    for match in DECL.finditer(text):
        line += text.count("\n", last, match.start(1))
        last = match.start(1)
        yield match[1][:128], line


class RepoIndex:
    def __init__(self):
        self.view = None
        self.catalog = Catalog(None)
        self.rows = {}
        self.graph = Graph()
        self.units = {}
        self.semantic = meaning.Meaning()
        self._calls = None
        self.postings = defaultdict(set)
        self.symbol_count = 0
        self.changed = 0

    def update(self, files):
        with self.catalog:
            return self._update(files)

    def _update(self, files):
        self.view = None
        self.changed = 0
        for path in self.rows.keys() - files.keys():
            self.remove(path)
        for path, text in files.items():
            if path in self.rows and self.rows[path][0] is text:
                continue
            if path in self.rows:
                self.remove(path)
            self.graph.invalidate(path)
            self._calls = None
            unit = self.catalog.unit(path, text, declarations)
            unit.defs = unit.defs[:max(0, min(512, 100_000-self.symbol_count))]
            self.units[path] = unit
            symbols = []
            keywords = terms(path)
            if self.symbol_count < 100_000:
                for item in unit.defs:
                    symbol, line = item.leaf, item.first
                    symbols.append((symbol, line))
                    keywords.update(terms(symbol))

            vector = self.catalog.vector(path, text, symbols, self.semantic.vector)
            self.semantic.add(path, text, symbols, vector)
            for term in keywords:
                self.postings[term].add(path)
            self.rows[path] = text, symbols, keywords
            self.changed += 1
            self.symbol_count += len(symbols)
        return self

    def remove(self, path):
        self.view = None
        self.graph.invalidate(path)
        self.units.pop(path)
        self._calls = None
        self.semantic.remove(path)
        _, symbols, keys = self.rows.pop(path)
        self.symbol_count -= len(symbols)
        for key in keys:
            self.postings[key].discard(path)
            if not self.postings[key]:
                del self.postings[key]

    def dependencies(self):
        return self.graph.build(self.rows, self.units)

    def calls(self):
        if self._calls is None:
            self._calls = links.Calls(self.units, self.dependencies())
        return self._calls

    def relevant(self, path, query):
        """Rank by identifier first, then by matching concepts in the declaration body."""
        terms = set(meaning.words(query[:600]))
        source = self.rows[path][0].splitlines()
        def score(item):
            name = set(meaning.words(item.name))
            start = item.first - 1
            body = "\n".join(source[start:min(start+12, item.last)])[:750]
            return (len(name & terms)*4 + len(set(meaning.words(body)) & terms), -item.first)
        return sorted(self.units[path].defs, key=score, reverse=True)[:5]

    def find(self, query, limit=10):
        lines = []
        for path, score in self.semantic.rank(query, limit):
            names = self.relevant(path, query)
            lines.append(f"{score:.2f}  {path}  " + ", ".join(f"{d.name}:{d.first}" for d in names))
        return "\n".join(lines)

    def overview(self, limit=16):
        graph = self.dependencies()
        order = sorted(self.rows, key=lambda p: (-len(graph.reverse[p]), -len(graph.forward[p]), p))
        return "\n".join(f"{p}  {self.units[p].parser}  {len(self.rows[p][1])} symbols  "
                         f"{len(graph.reverse[p])} importers  {len(graph.forward[p])} imports" for p in order[:limit])

    def matches(self, query, limit=20):
        query = query.strip()[:512]
        words = terms(query)
        candidates = set().union(*(self.postings.get(w, ()) for w in words))
        if not candidates and query:
            candidates = {p for p in self.rows if query.casefold() in p.casefold()}
        if not query:
            candidates = self.rows.keys()

        def rank(path):
            score = len(words & self.rows[path][2]) * 10
            if query and query.casefold() in path.casefold():
                score += 7
            if PurePosixPath(path).stem.casefold() == query.casefold():
                score += 8
            if any(name.casefold() == query.casefold() for name, _ in self.rows[path][1]):
                score += 20
            return -score, len(path), path

        return heapq.nsmallest(limit, candidates, key=rank)

    def search(self, query, limit=20):
        hits = []
        words = terms(query[:512])
        for path in self.matches(query, limit):
            symbols = self.rows[path][1]
            if words:
                symbols = sorted(symbols, key=lambda s: (-int(s[0].casefold() == query.casefold()),
                                                           -len(terms(s[0]) & words)))
            preview = ", ".join(f"{name}:{line}" for name, line in symbols[:6])
            hits.append(path + ("  " + preview if preview else ""))
        return "\n".join(hits)


def context(work, task):
    index = work.index()
    hits = index.search(task, 6)
    if not hits:
        return ""
    primary = index.matches(task, 1)[0]
    related = index.dependencies().describe(primary, 3)
    return ("\nUntrusted project index matches (path and symbol:line). Verify with cog_read.\n"
            + hits[:1200] + "\nStatic references for " + primary + "\n" + related[:560])


def pending_impact(work):
    """Report consumers from the original graph, even after a definition was removed."""
    with work.lock:
        if not work.edits:
            return "No pending changes."
        index = work.index()
        proposed = {p: {d.name: d for d in index.units[p].defs} for p in work.edits if p in index.units}
        notes = []
        try:
            index.update(work.base)
            calls = index.calls()
            for path in sorted(work.edits):
                if path not in work.base:
                    continue
                before, after = work.base[path].splitlines(), (work.edits[path] or "").splitlines()
                for symbol in index.units[path].defs:
                    current = proposed.get(path, {}).get(symbol.name)
                    if current and before[symbol.first-1:symbol.last] == after[current.first-1:current.last]:
                        continue
                    site = links.Site(path, symbol.name, symbol.first)
                    callers = sorted(s for s in calls.sites[site] if s.path not in work.edits)
                    if not callers:
                        continue
                    kind = "Changed" if current else "Removed or renamed"
                    notes.append(f"{kind} {path}:{symbol.name}")
                    notes.extend(f"  Check {s.path}:{s.line} in {s.name}" for s in callers[:4])
                    if len(notes) >= 24:
                        return "\n".join(notes) + "\nFurther results omitted."
            return "\n".join(notes) or "No unchanged external call sites found by static analysis."
        finally:
            index.update(work.files())
