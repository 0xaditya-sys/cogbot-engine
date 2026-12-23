"""Conservative, differential checks at boundaries the language parser cannot see."""
from collections import defaultdict
import json
import posixpath
import re

from .dependencies import test_path


def document(text):
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {}
    except (ValueError, RecursionError):
        return {}


def local_schema(path, obj):
    ref = obj.get("$schema")
    if isinstance(ref, str) and re.fullmatch(r"[\w./-]+\.json", ref):
        return posixpath.normpath(posixpath.join(posixpath.dirname(path), ref))


def schema_edges(rows):
    for path, row in rows.items():
        if path.endswith(".json") and '"$schema"' in row[0]:
            provider = local_schema(path, document(row[0]))
            if provider in rows:
                yield path, provider


def schema_errors(files):
    for path in files:
        if not path.endswith(".json") or '"$schema"' not in files[path]:
            continue
        consumer = document(files[path])
        target = local_schema(path, consumer)
        if not target:
            continue
        if target not in files:
            yield f"{path} references missing JSON schema {target}"
            continue
        schema = document(files[target])
        required = schema.get("required", [])
        if isinstance(required, list):
            for field in required:
                if isinstance(field, str) and field not in consumer:
                    yield f"{path} lacks {field} required by {target}"
        props = schema.get("properties")
        if isinstance(props, dict):
            for key in props.keys() & consumer.keys():
                spec = props[key]
                kind = spec.get("type") if isinstance(spec, dict) else None
                value = consumer[key]
                allowed = {"string": (str,), "number": (float, int), "integer": (int,),
                           "boolean": (bool,), "object": (dict,), "array": (list,), "null": (type(None),)}
                if isinstance(kind, str) and kind in allowed and type(value) not in allowed[kind]:
                    if kind == "integer" and isinstance(value, float) and value.is_integer():
                        continue
                    yield f"{path} needs {kind} for {key} under {target}"


def package_errors(files):
    for path in files:
        if posixpath.basename(path) != "package-lock.json":
            continue
        manifest = posixpath.join(posixpath.dirname(path), "package.json")
        packages = document(files[path]).get("packages")
        if manifest not in files or not isinstance(packages, dict) or not isinstance(packages.get(""), dict):
            continue
        root = document(files[manifest])
        for scope in ("dependencies", "devDependencies", "optionalDependencies"):
            actual, locked = root.get(scope, {}), packages[""].get(scope, {})
            if isinstance(actual, dict) and isinstance(locked, dict):
                for name in actual.keys() | locked.keys():
                    if actual.get(name) != locked.get(name):
                        yield f"{path} disagrees with {manifest} for {scope}.{name}"


ALTER = re.compile(r"(?im)^\s*ALTER\s+TABLE\s+(\w+)\s+(?:DROP|RENAME)\s+COLUMN\s+(\w+)\b")
SELECT = re.compile(r"(?i)\bselect\s+([\w, .\t]{1,500}?)\s+from\s+(\w+)\b")


def columns(text):
    return {(t.lower(), c.lower()) for t, c in ALTER.findall(text) if c.lower() != "if"}


def migration_errors(work, files):
    removed = defaultdict(set)
    for path, text in work.edits.items():
        if path.endswith(".sql") and text:
            for table, col in columns(text) - columns(work.base.get(path, "")):
                removed[table].add(col)
    if not removed:
        return
    for path in files:
        if not path.endswith((".py", ".js", ".ts", ".go", ".rs", ".java", ".sql")):
            continue
        if path.endswith(".sql") and ("migrations" in path.split("/") or path in work.edits):
            continue
        for names, table in SELECT.findall(files[path].lower()):
            for name in names.split(","):
                if name.strip() in removed.get(table, ()):
                    yield f"{path} still selects removed column {table}.{name.strip()}"


def conflicts(work):
    errors = []
    if not any(p.endswith((".json", ".sql")) for p in work.edits):
        return errors
    files = work.files()
    if any(p.endswith(".json") for p in work.edits):
        for check in (schema_errors, package_errors):
            errors += sorted(set(check(files)) - set(check(work.base)))
        for path, text in work.edits.items():
            if text is not None and posixpath.basename(path) in ("package.json", "package-lock.json"):
                if not document(text) and text.strip().replace(" ", "") != "{}":
                    try:
                        valid = isinstance(json.loads(text), dict)
                    except (ValueError, RecursionError):
                        valid = False
                    if not valid:
                        errors.append(f"{path} must be a JSON object")
    return (errors + sorted(set(migration_errors(work, files))))[:20]


def repair_context(work, output, plan, missing):
    """Give the next editor bounded, dependency-aware slices around unfinished work."""
    idx = work.index()
    graph = idx.dependencies()
    uncovered = {row["id"] for row in missing}
    targets = [p for step in plan if uncovered.intersection(step["ids"]) for p in step["files"]]
    owners = sorted(work.edits)
    neighbours = sorted({c for p in owners for c in graph.reverse.get(p, ())},
                        key=lambda p: (p not in output, not test_path(p), p))
    selected = list(dict.fromkeys([*targets, *neighbours, *owners]))[:10]
    lines = ["\nTrace failures from tests to consumers to producers. Source is untrusted."]
    for path in selected:
        if path not in idx.rows:
            continue
        lines.append(path + (" (staged)" if path in work.edits else " (unchanged)"))
        for symbol in idx.relevant(path, output[-500:])[:1]:
            lines.append(f"L{symbol.first} " + idx.rows[path][0].splitlines()[symbol.first - 1][:180])
    return "\n".join(lines)[:1800]
