"""Static checks and review guidance for edits to a producer and its wrapper.

Never execute model output. Unknown control flow is left for the project's tests.
"""
import ast
from pathlib import PurePosixPath
import re

from . import syntax


def guidance(path, request):
    """Select language pitfalls by operation, independently of project identifiers."""
    ext = PurePosixPath(path).suffix
    js = ext in {".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".mts", ".cts"}
    notes = []
    if re.search(r"round|integer|divi|negative|whole|percent|multiple|clamp|range|limit|ratio", request, re.I):
        notes.append("Trace zero, exact endpoints, just outside and halfway values. "
                     "Keep precision until the specified rounding step. Track units separately.")
        if js:
            notes.append("Number includes fractions and non-finite values. Math.round breaks ties "
                         "toward positive infinity. % is signed remainder. Avoid 32-bit coercion.")
        elif ext == ".py":
            notes.append("Python // floors, / yields float and round ties to even. "
                         "Prefer exact integer arithmetic for integer outputs.")
        elif ext in {".rs", ".go"}:
            notes.append("Signed integer division truncates toward zero. Consider negative remainders "
                         "and overflow. Match the declared return type without new imports.")
    if re.search(r"string|character|replace|escape|trim|unicode|whitespace|prefix|suffix|separator", request, re.I):
        notes.append("Trace empty, repeated and mixed characters. Preserve characters outside the rule.")
        if js:
            notes.append("JS string iteration uses code points, indexing uses UTF-16 units. "
                         "String.replace with a literal changes only the first match. Escape JSON once.")
    return " ".join(notes)


def python_flow(source, target):
    """Trace straight-line local definitions to the first return. None means unknown."""
    def reads(expr, live):
        for node in ast.walk(expr):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in live:
                return True
            if isinstance(node, ast.Call) and ast.unparse(node.func) == target:
                return True
        return False

    live = set()
    for statement in ast.parse(source).body[0].body:
        if isinstance(statement, ast.Return):
            return statement.value is not None and reads(statement.value, live)
        if isinstance(statement, ast.Expr):
            if isinstance(statement.value, ast.Call) and ast.unparse(statement.value.func) != target:
                return None
            continue
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            name = statement.targets[0]
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            name = statement.target
        else:
            return None
        if not isinstance(name, ast.Name):
            return None
        if reads(statement.value, live):
            live.add(name.id)
        else:
            live.discard(name.id)
    return None


def walk(node):
    pending = [node]
    while pending:
        current = pending.pop()
        yield current
        pending.extend(reversed(current.named_children))


def tree(path, source):
    kind = syntax.GRAMMARS.get(PurePosixPath(path).suffix)
    language = syntax.language(kind) if kind else None
    if language is None:
        return
    from tree_sitter import Parser
    root = Parser(language).parse(source.encode()).root_node
    if not root.has_error:
        return root


def binding(node):
    if node.type in {"lexical_declaration", "variable_declaration"} and node.named_child_count == 1:
        node = node.named_children[0]
    if node.type in {"variable_declarator", "let_declaration"}:
        return node.child_by_field_name("name") or node.child_by_field_name("pattern"), node.child_by_field_name("value")
    if node.type == "short_var_declaration":
        left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
        if left and left.named_child_count == 1:
            return left.named_children[0], right
    return None, None


def reads_result(expression, live, target):
    for node in walk(expression):
        if node.type == "identifier" and node.text in live:
            return True
        if node.type == "call_expression":
            fn = node.child_by_field_name("function")
            if fn and re.sub(rb"\s+", b"", fn.text) == target:
                return True
    return False


def native_flow(path, source, target):
    root = tree(path, source + "\n" if path.endswith(".go") else source)
    if root is None:
        return None
    fn = next((n for n in walk(root) if n.type in ("function_declaration", "function_item")), None)
    body = fn.child_by_field_name("body") if fn else None
    if not body:
        return None
    live = set()
    # Go wraps the block's statements in a statement_list. Do not descend
    # into nested control flow where a binding may have a different scope.
    statements = []
    for child in body.named_children:
        group = child.named_children if child.type == "statement_list" else [child]
        statements.extend(n for n in group if "comment" not in n.type)
    for i, node in enumerate(statements):
        if node.type == "return_statement" or (path.endswith(".rs") and i == len(statements)-1):
            return reads_result(node, live, target.encode())
        if node.type == "expression_statement" and node.named_children and node.named_children[0].type == "call_expression":
            continue
        name, value = binding(node)
        if not name or name.type != "identifier" or not value:
            return None
        if reads_result(value, live, target.encode()):
            live.add(name.text)
        else:
            live.discard(name.text)
    return None


def delegation(caller, new, original):
    """A direct forwarding wrapper must still use the originally qualified function."""
    if not original or caller.source == new:
        return
    target = original.call.split("(")[0]
    used = (python_flow(new, target) if caller.path.endswith(".py")
            else native_flow(caller.path, new, target))
    if used is False:
        raise ValueError(f"{caller.path}: {caller.name} discards the result of {target}. "
                         f"Return an expression derived from {original.call}.")


def arity(fn):
    """Return bounds only for plain, statically typed parameter lists."""
    params = fn.child_by_field_name("parameters")
    if not params:
        return
    low = high = 0
    for p in params.named_children:
        if "comment" in p.type:
            continue
        if p.type == "parameter_declaration":  # Go groups x, y int
            count = len(p.children_by_field_name("name")) or 1
        elif p.type in {"required_parameter", "optional_parameter", "parameter"}:
            if b"..." in p.text or p.text.startswith(b"this:"):
                return
            count = 1
        else:
            return
        high += count
        if p.type != "optional_parameter" and not p.child_by_field_name("value"):
            low = high
    return low, high


def facts(path, source):
    root = tree(path, source)
    definitions, calls, ambiguous = {}, [], set()
    if not root:
        return definitions, calls
    for node in walk(root):
        if node.type in {"function_declaration", "function_item", "function_signature"}:
            name = node.child_by_field_name("name")
            if name:
                label = name.text.decode()
                if label in definitions or node.type == "function_signature":
                    ambiguous.add(label)
                definitions[label] = arity(node)
        elif node.type == "call_expression":
            fn, args = node.child_by_field_name("function"), node.child_by_field_name("arguments")
            if not fn or not args:
                continue
            parts = [a for a in args.named_children if "comment" not in a.type]
            if any(a.type in {"spread_element", "variadic_argument"} for a in parts):
                continue
            if path.endswith(".go") and len(parts) == 1 and parts[0].type == "call_expression":
                continue  # A single Go call can expand into multiple values.
            calls.append((fn.text.decode().replace("::", "."), len(parts), node.start_point.row + 1))
    return {k: v for k, v in definitions.items() if k not in ambiguous and v}, calls


TYPED = (".ts", ".tsx", ".mts", ".cts", ".go", ".rs")


def trusted_target(source, expr, site, unit):
    """Exclude member dispatch, dynamic lookups and unrelated names."""
    if not site or site.path == source or "." in site.name:
        return False
    if source.endswith(".go"):
        return "." not in expr and PurePosixPath(source).parent == PurePosixPath(site.path).parent
    if source.endswith(".rs"):
        return expr.split(".")[-2:] == [PurePosixPath(site.path).stem, site.name]
    if "." not in expr:
        return expr in unit.origins
    prefix = expr.split(".")[0]
    return expr == prefix + "." + site.name and unit.origins.get(prefix) == PurePosixPath(site.path).stem


def violations(index, paths, changed):
    cache = {}

    def inspect(path):
        if path not in cache:
            cache[path] = facts(path, index.rows[path][0])
        return cache[path]

    graph, deps = index.calls(), index.dependencies()
    for path in sorted(paths):
        unit = index.units.get(path)
        if not unit or unit.parser != "tree-sitter" or not path.endswith(TYPED):
            continue
        scopes = {(expr, line): scope for scope, expr, line in unit.calls}
        for expr, count, line in inspect(path)[1]:
            scope = scopes.get((expr, line))
            if scope is None:
                continue
            target = graph.resolve(deps, path, unit, scope, expr)
            if not trusted_target(path, expr, target, unit):
                continue
            if path not in changed and target.path not in changed:
                continue
            limits = inspect(target.path)[0].get(target.name)
            if limits and not limits[0] <= count <= limits[1]:
                yield (path, scope, expr, target.path, limits, count), line


def changed_calls(work):
    """Compare both snapshots, including unchanged consumers of changed signatures."""
    changed = {path for path in work.edits if path.endswith(TYPED)}
    if not changed:
        return []
    with work.lock:
        index = work.index()
        paths = changed.copy()
        for path in changed:
            paths.update(index.dependencies().reverse.get(path, ()))
        now = list(violations(index, paths, changed))
        if not now:
            return []
        try:
            index.update(work.base)
            prior = [key for key, _ in violations(index, paths, changed)]
        finally:
            index.update(work.files())
    errors = []
    for key, line in now:
        if key in prior:
            prior.remove(key)
            continue
        path, _, expr, origin, (low, high), count = key
        expected = str(low) if low == high else f"{low} to {high}"
        errors.append(f"{path}:{line} calls {expr} with {count} arguments. "
                      f"Expected {expected} from {origin}. Update the caller and definition together.")
    return errors[:12]
