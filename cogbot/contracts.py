"""Conservative checks for direct imports and calls across changed Python modules."""
import ast
import inspect
import posixpath

from .dependencies import imports


def parse(source):
    try:
        return ast.parse(source).body
    except (ValueError, SyntaxError, RecursionError):
        return []


def exports(source):
    result = {}
    for node in parse(source):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            result[node.name] = None if node.decorator_list else signature(node.args)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                result[alias.asname or alias.name] = None
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    result[target.id] = None
        elif isinstance(node, ast.ClassDef):
            result[node.name] = None
    return result


def annotation(arg):
    if isinstance(arg.annotation, ast.Name) and arg.annotation.id in {"int", "float", "str", "bytes", "bool"}:
        return arg.annotation.id
    return inspect.Parameter.empty


def signature(args):
    p = inspect.Parameter
    params = []
    positional = args.posonlyargs + args.args
    for i, arg in enumerate(positional):
        kind = p.POSITIONAL_ONLY if i < len(args.posonlyargs) else p.POSITIONAL_OR_KEYWORD
        default = p.empty if i < len(positional) - len(args.defaults) else None
        params.append(p(arg.arg, kind, default=default, annotation=annotation(arg)))
    if args.vararg:
        params.append(p(args.vararg.arg, p.VAR_POSITIONAL))
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        params.append(p(arg.arg, p.KEYWORD_ONLY, default=p.empty if default is None else None, annotation=annotation(arg)))
    if args.kwarg:
        params.append(p(args.kwarg.arg, p.VAR_KEYWORD))
    return inspect.Signature(params)


def mismatches(path, source, modules, lost):
    bindings, removed = {}, set()
    body = parse(source)
    for node in body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name.replace(".", "/")
                if name in modules:
                    prefix = alias.asname or alias.name
                    removed.update(prefix + "." + symbol for symbol in lost.get(name, ()))
                    for symbol, sig in modules[name].items():
                        bindings[prefix + "." + symbol] = sig
        elif isinstance(node, ast.ImportFrom) and not node.module:
            # from . import pricing as p  ->  p.total(...)
            base = next(imports(path, ast.unparse(node)), "")
            for alias in node.names:
                origin = posixpath.join(base, alias.name)
                prefix = alias.asname or alias.name
                removed.update(prefix + "." + symbol for symbol in lost.get(origin, ()))
                for symbol, sig in modules.get(origin, {}).items():
                    bindings[prefix + "." + symbol] = sig
        elif isinstance(node, ast.ImportFrom) and node.module:
            name = next(imports(path, ast.unparse(node)), None)
            for alias in node.names:
                origin = posixpath.join(name or "", alias.name)
                prefix = alias.asname or alias.name
                if origin in modules and alias.name not in modules.get(name, {}):
                    removed.update(prefix + "." + symbol for symbol in lost.get(origin, ()))
                    for symbol, sig in modules[origin].items():
                        bindings[prefix + "." + symbol] = sig
                if name not in modules:
                    continue
                if alias.name not in modules[name]:
                    if alias.name in lost.get(name, set()):
                        yield f"{path} imports missing {name}.{alias.name}"
                else:
                    bindings[alias.asname or alias.name] = modules[name][alias.name]
    if not bindings and not removed:
        return
    for statement in body:
        for call in ast.walk(statement):
            if not isinstance(call, ast.Call) or not isinstance(call.func, (ast.Name, ast.Attribute)):
                continue
            name = ast.unparse(call.func)
            if name in removed:
                yield f"{path} calls missing {name}"
                continue
            sig = bindings.get(name)
            if sig is None or any(isinstance(a, ast.Starred) for a in call.args) or any(
                    not kw.arg for kw in call.keywords):
                continue
            try:
                bound = sig.bind(*call.args, **{kw.arg: kw.value for kw in call.keywords})
                for param, value in bound.arguments.items():
                    expected = sig.parameters[param].annotation
                    if expected is inspect.Parameter.empty or not isinstance(value, ast.Constant):
                        continue
                    actual = type(value.value).__name__
                    if actual == expected or actual not in {"int", "float", "str", "bytes", "bool"}:
                        continue
                    if (expected == "float" and actual in {"int", "bool"}) or (expected == "int" and actual == "bool"):
                        continue
                    yield f"{path} calls {name} with {actual} for {param}, expected {expected}"
            except TypeError as exc:
                yield f"{path} calls {name} with incompatible arguments ({exc})"


def reexports(path, source):
    """Follow plain module-level aliases only. Do not infer wildcard or dynamic exports."""
    for node in parse(source):
        if isinstance(node, ast.ImportFrom) and node.module:
            origin = next(imports(path, ast.unparse(node)), None)
            if origin:
                for alias in node.names:
                    if alias.name != "*":
                        yield alias.asname or alias.name, origin, alias.name


def broken(work):
    """Return only new issues, including call sites outside the patch."""
    files = work.files()
    index = work.index()
    graph = index.dependencies()
    changed = {p for p in work.edits if p.endswith(".py")}
    consumers = set(changed)
    frontier = changed.copy()
    while frontier:
        following = set()
        for path in frontier:
            for caller in graph.reverse.get(path, ()):
                if caller in consumers or not caller.endswith(".py"):
                    continue
                consumers.add(caller)
                if any(reexports(caller, files[caller])):
                    following.add(caller)
        frontier = following
    paths = changed | {q for p in consumers for q in graph.forward.get(p, ()) if q.endswith(".py")}

    lost = {}

    def issues(snapshot):
        modules, forwarded = {}, []
        for path in sorted(paths):
            if path in snapshot:
                name = posixpath.splitext(path)[0].removesuffix("/__init__")
                symbols = exports(snapshot[path])
                forwarded.extend((symbols, *link) for link in reexports(path, snapshot[path]))
                if path in changed and path in work.base and snapshot is files:
                    removed = set(exports(work.base[path])) - set(symbols)
                    lost[name] = lost[name.removeprefix("src/")] = removed
                modules[name] = symbols
                modules.setdefault(name.removeprefix("src/"), symbols)
        # Propagate known signatures through facades. Bound cycles and ambiguous names.
        for _ in range(min(len(forwarded), 16)):
            progress = False
            for symbols, alias, origin, name in forwarded:
                sig = modules.get(origin, {}).get(name)
                if sig is not None and symbols.get(alias) is None:
                    symbols[alias] = sig
                    progress = True
            if not progress:
                break
        return {issue for path in consumers if path in snapshot and path.endswith(".py")
                for issue in mismatches(path, snapshot[path], modules, lost if snapshot is files else {})}

    # Missing symbols for constants, dynamic exports or re-exports are ambiguous.
    # Only report losing a formerly indexed symbol or a newly incompatible call.
    try:
        return sorted(issues(files) - issues(work.base))[:12]
    except (ValueError, RecursionError, SyntaxError):
        return ["Python call check inconclusive. Inspect changed signatures."]


def dangling_calls(work):
    """Find previously resolved cross-file calls left behind by a rename or removal.

    Compare the caller's actual expression and import target on each snapshot.
    Only trust parsed declarations, never a text search or an unrelated global name.
    """
    from . import syntax
    from .links import Site
    from pathlib import PurePosixPath

    with work.lock:
        idx = work.index()
        removed = []
        for path in sorted(work.edits):
            if path not in idx.units or path not in work.base or PurePosixPath(path).suffix not in syntax.GRAMMARS:
                continue
            unit = idx.units[path]
            if unit.parser != "tree-sitter":
                continue
            prior = syntax.parse(path, work.base[path], lambda _: ())
            names = {s.name for s in unit.defs}
            for old in prior.defs:
                if old.kind in ("function_declaration", "function_item") and old.name not in names:
                    removed.append(Site(path, old.name, old.first))
        if not removed:
            return []
        references = set()
        try:
            idx.update(work.base)
            calls, deps = idx.calls(), idx.dependencies()
            for target in removed:
                for source in {s.path for s in calls.sites[target] if s.path != target.path}:
                    unit = idx.units[source]
                    if unit.parser != "tree-sitter":
                        continue
                    for scope, expr, _ in unit.calls:
                        if calls.resolve(deps, source, unit, scope, expr) == target:
                            references.add((source, expr, target.path, target.name))
        finally:
            idx.update(work.files())
        findings = []
        calls, deps = idx.calls(), idx.dependencies()
        for path, expr, origin, name in sorted(references):
            if path not in idx.units:
                continue
            unit = idx.units[path]
            for scope, current, line in unit.calls:
                if current == expr and calls.resolve(deps, path, unit, scope, expr) is None:
                    findings.append(f"{path}:{line} still calls {expr} after removal of {origin}:{name}")
                    break
            if len(findings) >= 12:
                break
        return findings


def findings(work):
    from .semantics import changed_calls
    from .refactor import orphaned
    from .boundaries import broken_routes
    from .impact import conflicts
    return conflicts(work) + broken_routes(work) + orphaned(work) + broken(work) + dangling_calls(work) + changed_calls(work) + missing_exports(work)


def module_exports(source):
    """Recognize statically declared ES exports, skipping dynamic or wildcard providers."""
    import re
    if re.search(r"(?m)^\s*export\s+\*|module\.exports|/\*|`", source):
        return None
    names = set(re.findall(
        r"(?m)^[ \t]*export\s+(?:declare\s+)?(?:async\s+)?"
        r"(?:function|class|const|let|var|type|interface|enum)\s+([\w$]+)", source))
    for group in re.findall(r"(?m)^\s*export\s+(?:type\s+)?\{([^{}]+)\}", source):
        names.update(item.split()[-1] for item in group.split(",") if item.strip())
    return names


def missing_exports(work):
    """Report existing ES imports that lose a named export, including aliased imports."""
    import re
    from .dependencies import JS
    changed = [p for p in work.edits if p.endswith(JS) and p in work.base and work.edits[p] is not None]
    if not changed:
        return []
    deps = work.index().dependencies()
    files = work.files()
    errors = []
    for path in sorted(changed):
        before, after = module_exports(work.base[path]), module_exports(files[path])
        if not before or after is None or not before - after:
            continue
        stem = posixpath.splitext(path)[0]
        aliases = {path, stem, stem.removesuffix("/index"), stem+".js"}
        for caller in sorted(deps.reverse.get(path, ())):
            for group, spec in re.findall(
                    r"""(?m)^\s*(?:import|export)\s+(?:type\s+)?\{([^{}]+)\}\s+from\s*['"](\.[^'"]+)['"]""",
                    files[caller]):
                origin = posixpath.normpath(posixpath.join(posixpath.dirname(caller), spec))
                if origin not in aliases:
                    continue
                for item in group.split(","):
                    name = item.strip().removeprefix("type ").split(" ")[0]
                    if name in before - after:
                        errors.append(f"{caller} imports missing {name} from {path}")
                        if len(errors) >= 12:
                            return errors
    return errors


def validate_snapshot(work, opts):
    """Protect unchanged callers, imports and tests while a proposal awaits approval."""
    from .workspace import Workspace
    from .dependencies import test_path
    if not work.edits:
        return
    current = Workspace(work.root, getattr(opts, "include_untracked", False), previous=work)
    unrelated = {p for p in current.base.keys() | work.base.keys()
                 if p not in work.edits and current.base.get(p) != work.base.get(p)}
    if not unrelated:
        return
    # Check both graphs. A newly added caller does not occur in the original.
    for snapshot in (work, current):
        graph = snapshot.index().dependencies()
        related = set(work.edits)
        for edges in (graph.forward, graph.reverse):
            pending = list(work.edits)
            seen = set(pending)
            while pending:
                for name in edges.get(pending.pop(), ()):
                    if name not in seen:
                        seen.add(name)
                        pending.append(name)
            related.update(seen)
        stale = sorted(p for p in unrelated if p in related or test_path(p))
        if stale:
            raise ValueError("A dependency, caller or test changed. Refresh before applying: " +
                             ", ".join(stale[:6]))
