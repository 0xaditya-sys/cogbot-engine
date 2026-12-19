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


def signature(args):
    p = inspect.Parameter
    params = []
    positional = args.posonlyargs + args.args
    for i, arg in enumerate(positional):
        kind = p.POSITIONAL_ONLY if i < len(args.posonlyargs) else p.POSITIONAL_OR_KEYWORD
        default = p.empty if i < len(positional) - len(args.defaults) else None
        params.append(p(arg.arg, kind, default=default))
    if args.vararg:
        params.append(p(args.vararg.arg, p.VAR_POSITIONAL))
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        params.append(p(arg.arg, p.KEYWORD_ONLY, default=p.empty if default is None else None))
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
        elif isinstance(node, ast.ImportFrom) and node.module:
            name = next(imports(path, ast.unparse(node)), None)
            if name not in modules:
                continue
            for alias in node.names:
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
                sig.bind(*([None] * len(call.args)), **{kw.arg: None for kw in call.keywords})
            except TypeError as exc:
                yield f"{path} calls {name} with incompatible arguments ({exc})"


def broken(work):
    """Return only new issues, including call sites outside the patch."""
    files = work.files()
    index = work.index()
    graph = index.dependencies()
    changed = {p for p in work.edits if p.endswith(".py")}
    consumers = set(changed)
    for path in changed:
        consumers.update(graph.reverse[path])
    paths = changed | {q for p in consumers for q in graph.forward.get(p, ()) if q.endswith(".py")}

    lost = {}

    def issues(snapshot):
        modules = {}
        for path in sorted(paths):
            if path in snapshot:
                name = posixpath.splitext(path)[0].removesuffix("/__init__")
                symbols = exports(snapshot[path])
                if path in changed and path in work.base and snapshot is files:
                    removed = set(exports(work.base[path])) - set(symbols)
                    lost[name] = lost[name.removeprefix("src/")] = removed
                modules[name] = symbols
                modules.setdefault(name.removeprefix("src/"), symbols)
        return {issue for path in consumers if path in snapshot and path.endswith(".py")
                for issue in mismatches(path, snapshot[path], modules, lost if snapshot is files else {})}

    # Missing symbols for constants, dynamic exports or re-exports are ambiguous.
    # Only report losing a formerly indexed symbol or a newly incompatible call.
    try:
        return sorted(issues(files) - issues(work.base))[:12]
    except (ValueError, RecursionError, SyntaxError):
        return ["Python call check inconclusive. Inspect changed signatures."]
