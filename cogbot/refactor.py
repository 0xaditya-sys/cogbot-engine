"""Conservative module moves. Only rewrite unambiguous import references."""
import ast
import posixpath as pp
import re

from .dependencies import JS, RELATIVE, imports


def relative(path, spec):
    return pp.normpath(pp.join(pp.dirname(path), spec))


def js_update(source, caller, old, new):
    def replace(m):
        spec = m[1]
        resolved = relative(caller, spec)
        stem = pp.splitext(old)[0]
        if caller == old:
            target = resolved
        elif resolved == old:
            target = new
        elif resolved == stem:
            target = pp.splitext(new)[0]
        elif old.endswith((".ts", ".tsx")) and resolved == stem + ".js":
            target = pp.splitext(new)[0] + ".js"
        elif stem.endswith("/index") and resolved == stem[:-6]:
            target = pp.splitext(new)[0]
        else:
            return m[0]
        result = pp.relpath(target, pp.dirname(new if caller == old else caller) or ".")
        prefix = m[0][:m.start(1)-m.start()]
        return prefix + (result if result.startswith(".") else "./" + result) + m[0][-1]
    return RELATIVE.sub(replace, source)


def python_update(source, caller, old, new):
    old, new = (p[:-3].removeprefix("src/").replace("/", ".") for p in (old, new))
    if not all(s.isidentifier() for s in new.split(".")):
        raise ValueError("Choose an importable Python module name.")
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return source
    lines = source.encode().splitlines(True)
    edits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            module = node.module
            if node.level:
                parts = caller.removeprefix("src/").split("/")[:-node.level]
                module = ".".join(parts + [module])
            if module == old:
                row = node.lineno-1
                body = lines[row][node.col_offset:]
                found = re.match(rb"from\s+([\w.]+)\s+import\b", body)
                if found:
                    edits.append((row, node.col_offset+found.start(1), node.col_offset+found.end(1), new.encode()))
        elif isinstance(node, ast.Import):
            for item in node.names:
                if item.name == old and (item.asname or "." not in old):
                    suffix = "" if item.asname else " as " + old
                    edits.append((item.lineno-1, item.col_offset, item.col_offset+len(old.encode()), (new+suffix).encode()))
    for row, start, end, replacement in sorted(edits, reverse=True):
        lines[row] = lines[row][:start] + replacement + lines[row][end:]
    return b"".join(lines).decode()


def move(work, path, destination):
    files = work.files()
    if path not in work.base or path not in files:
        raise ValueError("Select an existing file.")
    if destination and (path.casefold() == destination.casefold() or
                        destination.casefold() in {p.casefold() for p in files}):
        raise ValueError("Destination already exists.")
    before = work.edits.copy()
    try:
        if destination:
            callers = set(work.index().dependencies().reverse.get(path, ()))
            content = files[path]
            if path.endswith(JS) and destination.endswith(JS):
                content = js_update(content, path, path, destination)
            elif path.endswith(".py") and pp.dirname(path) != pp.dirname(destination):
                if re.search(r"(?m)^\s*from\s+\.", content):
                    raise ValueError("Convert relative imports inside the moving module first.")
            work.edit(destination, "", content)
            for name in sorted(callers):
                source = files[name]
                if name.endswith(JS) and path.endswith(JS) and destination.endswith(JS):
                    updated = js_update(source, name, path, destination)
                elif all(p.endswith(".py") for p in (path, name, destination)):
                    updated = python_update(source, name, path, destination)
                else:
                    continue
                if source != updated:
                    work.edit(name, source, updated, whole=True)
        work.remove(path)
        if destination:
            work.moves = {**getattr(work, 'moves', {}), path: destination}
    except BaseException:
        work.edits = before
        raise
    return "Staged for review. Check dynamic imports and runtime references."


def orphaned(work):
    removed = {p for p, value in work.edits.items() if value is None}
    if not removed:
        return []
    files = work.files()
    idx = work.index()
    errors = []
    try:
        idx.update(work.base)
        graph = idx.dependencies()
        for path in sorted(removed):
            for name in sorted(graph.reverse.get(path, ())):
                if name not in files:
                    continue
                stem = pp.splitext(path)[0]
                names = {path, stem, stem.removesuffix("/index"), stem.removeprefix("src/"),
                         stem.removesuffix("/__init__"), stem+".js"}
                if files[name] == work.base[name] or names.intersection(imports(name, files[name])):
                    errors.append(f"{name} still depends on removed {path}. Update its imports.")
    finally:
        idx.update(files)
    return errors[:12]
