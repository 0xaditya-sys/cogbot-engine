"""Source ranges, scoped definitions, import aliases and call sites. Never import project code."""
import ast
from dataclasses import dataclass, field
from functools import lru_cache
import importlib
from pathlib import PurePosixPath
import re

from . import provision

GRAMMARS = {".js": "javascript", ".cjs": "javascript", ".mjs": "javascript", ".jsx": "javascript",
            ".ts": "typescript", ".tsx": "tsx", ".mts": "typescript", ".cts": "typescript",
            ".go": "go", ".rs": "rust"}
DEFINITIONS = {"function_declaration", "function_item", "method_declaration", "method_definition",
               "class_declaration", "abstract_class_declaration", "interface_declaration",
               "type_alias_declaration", "type_spec", "enum_declaration", "struct_item",
               "trait_item", "enum_item", "generator_function_declaration", "const_item",
               "variable_declarator", "type_item", "class", "public_field_definition"}


@dataclass(frozen=True)
class Symbol:
    name: str
    first: int
    last: int
    kind: str

    @property
    def leaf(self):
        return self.name.rsplit(".", 1)[-1]


@dataclass
class Unit:
    parser: str
    defs: list = field(default_factory=list)
    calls: list = field(default_factory=list)
    aliases: dict = field(default_factory=dict)
    modules: set = field(default_factory=set)
    origins: dict = field(default_factory=dict)


def python_unit(source):
    tree = ast.parse(source)
    unit = Unit("ast")
    stack = [(tree, "")]
    while stack:
        node, scope = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = (scope + "." + node.name).lstrip(".")
            first = min((d.lineno for d in node.decorator_list), default=node.lineno)
            unit.defs.append(Symbol(scope, first, node.end_lineno, type(node).__name__))
        elif isinstance(node, ast.Call) and len(unit.calls) < 2048:
            fn, parts = node.func, []
            while isinstance(fn, ast.Attribute) and len(parts) < 10:
                parts.append(fn.attr)
                fn = fn.value
            if isinstance(fn, ast.Name):
                unit.calls.append((scope, ".".join([fn.id, *reversed(parts)]), node.lineno))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                local = alias.asname or alias.name
                unit.aliases[local] = alias.name
                origin = node.module if isinstance(node, ast.ImportFrom) else alias.name
                if origin:
                    unit.origins[local] = origin.replace(".", "/")
        stack.extend((child, scope) for child in reversed(list(ast.iter_child_nodes(node))))
    return unit


@lru_cache(maxsize=6)
def language(kind):
    provision.enable()
    try:
        ts = importlib.import_module("tree_sitter")
        gram = "typescript" if kind == "tsx" else kind
        lib = importlib.import_module("tree_sitter_" + gram)
    except (ImportError, OSError):
        return None
    factory = "language_" + kind if gram == "typescript" else "language"
    return ts.Language(getattr(lib, factory)())


def syntax_unit(source, lang):
    from tree_sitter import Parser
    data = source.encode()
    root = Parser(lang).parse(data).root_node
    unit = Unit("tree-sitter")

    def value(node):
        return data[node.start_byte:node.end_byte][:240].decode(errors="replace") if node else ""

    stack = [(root, "")]
    while stack:
        node, scope = stack.pop()
        kind = node.type
        if kind in DEFINITIONS:
            name = value(node.child_by_field_name("name"))
            if name and len(unit.defs) < 512:
                declared = (scope + "." + name).lstrip(".")
                # A normal initializer executes in its enclosing function.
                # Keep arrow/function values as named call graph nodes.
                if kind == "variable_declarator" and scope:
                    initial = node.child_by_field_name("value")
                    if initial and initial.type in ("arrow_function", "function_expression", "generator_function"):
                        scope = declared
                else:
                    scope = declared
                parent = node.parent
                if parent and parent.type in ("lexical_declaration", "variable_declaration"):
                    node_start = parent.start_point.row
                else:
                    node_start = node.start_point.row
                unit.defs.append(Symbol(declared, node_start+1, node.end_point.row+1, kind))
        elif kind == "impl_item":
            scope = value(node.child_by_field_name("type"))
        elif kind in ("call_expression", "new_expression") and len(unit.calls) < 2048:
            fn = node.child_by_field_name("function") or node.child_by_field_name("constructor")
            if fn:
                unit.calls.append((scope, value(fn).replace("::", ".").replace("?.", "."), node.start_point.row+1))
        elif kind == "namespace_import" and node.named_children:
            parent = node.parent
            while parent and parent.type != "import_statement":
                parent = parent.parent
            if parent:
                spec = value(parent.child_by_field_name("source"))[1:-1]
                unit.origins[value(node.named_children[0])] = spec.rsplit("/", 1)[-1].split(".")[0]
        elif kind in ("import_specifier", "export_specifier", "use_as_clause"):
            name = value(node.child_by_field_name("name") or node.child_by_field_name("path"))
            alias = value(node.child_by_field_name("alias"))
            if alias and name:
                unit.aliases[alias] = name.split("::")[-1]
            if kind == "import_specifier" and name:
                parent = node.parent
                while parent and parent.type != "import_statement":
                    parent = parent.parent
                if parent:
                    spec = value(parent.child_by_field_name("source"))[1:-1]
                    unit.origins[alias or name] = spec.rsplit("/", 1)[-1].split(".")[0]
        elif kind in ("import_statement", "export_statement", "import_spec"):
            module = value(node.child_by_field_name("source") or node.child_by_field_name("path"))
            if module:
                unit.modules.add(module[1:-1])
        stack.extend((child, scope) for child in reversed(node.named_children))
    return unit


def parse(path, source, declarations):
    ext = PurePosixPath(path).suffix
    try:
        if ext in (".py", ".pyi"):
            return python_unit(source)
        if ext in GRAMMARS:
            lang = language(GRAMMARS[ext])
            if lang is not None:
                return syntax_unit(source, lang)
    except (ValueError, SyntaxError, RecursionError, OverflowError):
        pass
    unit = Unit("heuristic")
    for name, line in declarations(source):
        unit.defs.append(Symbol(name, line, line+23, "declaration"))
        if len(unit.defs) >= 200:
            break
    if ext in GRAMMARS:
        for i, line in enumerate(source.splitlines(), 1):
            if len(unit.calls) >= 2048:
                break
            for match in re.finditer(r"([\w$]+(?:[.:]+[\w$]+)*)\s*\(", line):
                if not re.search(r"\b(?:function|func|fn)\s*$", line[:match.start()]):
                    unit.calls.append(("", match[1].replace("::", "."), i))
    return unit


def check_syntax(path, old, new):
    """Reject a new parse failure only when the original source was clean."""
    kind = GRAMMARS.get(PurePosixPath(path).suffix)
    lang = language(kind) if kind else None
    if lang is None:
        return
    from tree_sitter import Parser
    parser = Parser(lang)
    root = parser.parse(new.encode()).root_node
    if root.has_error and not parser.parse((old or "").encode()).root_node.has_error:
        while True:
            child = next((c for c in root.children if c.has_error), None)
            if not child:
                break
            root = child
        raise ValueError(f"Invalid {kind} syntax at {path}:{root.start_point.row+1}. Proposal reverted.")
