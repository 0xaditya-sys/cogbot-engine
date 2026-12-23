"""Local syntax cache. Never deserialize executable objects or persist source text."""
import hashlib
import json
from pathlib import PurePosixPath
import sqlite3
from . import syntax


class Catalog:
    def __init__(self, folder):
        self.folder = folder
        self.hits = self.vector_hits = 0
        self.db = None

    def __enter__(self):
        if self.folder:
            try:
                self.folder.mkdir(exist_ok=True, parents=True, mode=0o700)
                self.db = sqlite3.connect(self.folder / "symbols-v1.sqlite", timeout=0.3)
                self.db.execute("PRAGMA trusted_schema=OFF")
                self.db.execute("CREATE TABLE IF NOT EXISTS vectors (path TEXT PRIMARY KEY, digest TEXT, data TEXT)")
                self.db.execute("CREATE TABLE IF NOT EXISTS units (path TEXT PRIMARY KEY, digest TEXT, data TEXT)")
            except (OSError, sqlite3.Error):
                self.close()
        return self

    def close(self):
        if self.db:
            self.db.close()
            self.db = None

    def __exit__(self, kind, *_):
        if self.db:
            try:
                if kind is None:
                    self.db.commit()
            except sqlite3.Error:
                pass
            finally:
                self.close()

    def vector(self, path, source, symbols, compute):
        if not self.db:
            return None
        stamp = hashlib.sha256(("v1" + json.dumps(symbols) + source[:24576]).encode()).hexdigest()
        try:
            row = self.db.execute("SELECT data FROM vectors WHERE path=? AND digest=?", (path, stamp)).fetchone()
            if row:
                value = json.loads(row[0])
                if isinstance(value, dict) and len(value) <= 160 and all(
                        len(k) == 24 and type(v) is int and 0 < v < 1000000 for k, v in value.items()):
                    self.vector_hits += 1
                    return value
            vector = compute(path, source, symbols)
            self.db.execute("INSERT OR REPLACE INTO vectors VALUES (?,?,?)", (path, stamp, json.dumps(vector)))
            return vector
        except (sqlite3.Error, ValueError, TypeError, RecursionError):
            self.close()
            return None

    def unit(self, path, source, declarations):
        if not self.db:
            return syntax.parse(path, source, declarations)
        grammar = syntax.GRAMMARS.get(PurePosixPath(path).suffix)
        parser = bool(grammar and syntax.language(grammar) is not None)
        key = hashlib.sha256(source.encode()).hexdigest() + str(parser)
        try:
            row = self.db.execute("SELECT data FROM units WHERE path=? AND digest=?", (path, key)).fetchone()
            if row:
                data = json.loads(row[0])
                result = syntax.Unit(data["parser"], [syntax.Symbol(*x) for x in data["defs"]],
                                     [tuple(x) for x in data["calls"]], data["aliases"],
                                     set(data["modules"]), data["origins"])
                self.hits += 1
                return result
        except (sqlite3.Error, ValueError, KeyError, TypeError, RecursionError):
            self.close()
        result = syntax.parse(path, source, declarations)
        if self.db:
            data = json.dumps(dict(vars(result), modules=sorted(result.modules),
                                   defs=[[d.name, d.first, d.last, d.kind] for d in result.defs]))
            try:
                if len(data) < 1000000:
                    self.db.execute("INSERT OR REPLACE INTO units VALUES (?,?,?)", (path, key, data))
            except sqlite3.Error:
                self.close()
        return result
