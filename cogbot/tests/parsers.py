"""Real package integration, executed by the installed private Python with -I."""
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
from cogbot.index import RepoIndex
from cogbot.meaning import matrix_library
from cogbot import focus
from types import SimpleNamespace

fixtures = {
    "ui/submit.ts": "export function saveItem(n: number): number { return n; }",
    "ui/bar.ts": 'import {saveItem as commit} from "./submit"; export const store = () => commit(4);',
    "ui/app.tsx": 'import {store} from "./bar"; export function App() { return <A x={store()} />; }',
    "web/lib.js": 'export function item() { return 1 }',
    "web/App.jsx": 'import {item} from "./lib"; export function Page() { return <B x={item()}/>; }',
    "core.go": "package main\nfunc sum(x int) int { return x }\n",
    "api.go": "package main\nfunc Total(x int) int { return sum(x) }\n",
    "src/core.rs": "pub fn amount(x: i32) -> i32 {x}",
    "src/lib.rs": "mod core; pub fn total(x: i32) -> i32 { crate::core::amount(x) }",
}
idx = RepoIndex().update(fixtures)
assert all(u.parser == "tree-sitter" for u in idx.units.values()), idx.units
for name, expected in (("saveItem", "App"), ("item", "Page"), ("sum", "Total"), ("amount", "total")):
    trace = idx.calls().trace(name)
    assert expected in trace, (trace, idx.units, idx.graph.forward)
assert matrix_library() is not None
assert idx.find("store submit sum amount item total")
print("Tree-sitter with JS, TS, TSX, JSX, Go and Rust, transitive call sites and local matrix search passed.")

# Keep the benchmark inputs outside the installed package. Exercise the actual
# retrieval path independently of inference, without loading the grader.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
from tickets import CASES, project

missed = []
for case in CASES:
    files = project(case)
    idx = RepoIndex().update(files)
    work = SimpleNamespace(files=lambda: files, index=lambda: idx)
    context = focus.snippets(work, case.prompt)
    if any(f"{path} lines " not in context for path in files):
        missed.append(case.name)
print(f"Cross-file context located both layers for {len(CASES)-len(missed)}/{len(CASES)} prompts.")
assert not missed, missed

from cogbot import coordinated
from cogbot.syntax import check_syntax

for case in CASES:
    files = project(case)
    idx = RepoIndex().update(files)
    work = SimpleNamespace(files=lambda: files, index=lambda: idx)
    pair = coordinated.pair(work, case.prompt, tuple(files))
    assert pair, case.name
    wrapper = coordinated.forwarder(pair)
    if wrapper:
        projection = wrapper.transform("result + 1")
        code = pair[1].replacement(projection)
        assert code.count(wrapper.call) == 1 and "result + 1" in code
        # Verify a local binding preserves the actual graph edge too.
        changed = files.copy()
        impl, caller = pair
        changed[caller.path] = files[caller.path].replace(caller.source, code)
        graph = RepoIndex().update(changed).calls()
        origin, = graph.lookup(caller.path + ":" + caller.name)
        target, = graph.lookup(impl.path + ":" + impl.name)
        assert target in graph.out[origin], (case.name, origin, graph.out[origin])
    for fn in pair:
        body = fn.source[len(fn.header):].strip()
        if case.ext != "py":
            body = body[:-1].strip()
        assert fn.replacement(body) == fn.source, fn
        assert fn.replacement(fn.source) == fn.source, fn
        if case.ext != "py":
            try:
                fn.replacement("return x; } extra(); {")
            except ValueError:
                pass
            else:
                raise AssertionError("scope escape")
    if case.ext != "py":
        path = next(iter(files))
        try:
            check_syntax(path, files[path], files[path] + "\n{((")
        except ValueError:
            pass
        else:
            raise AssertionError(path)
print("All five languages round-trip both function bodies. Broken syntax rejected.")

# Verify the installed grammars identify broken callers, including changed
# consumers, and clear the finding when both sides of a rename have migrated.
from cogbot import contracts
from cogbot.workspace import Workspace
from tempfile import TemporaryDirectory
for path, caller, before, after in (
    ("ui/submit.ts", "ui/bar.ts", "saveItem", "persistItem"),
    ("web/lib.js", "web/App.jsx", "item", "product"),
    ("core.go", "api.go", "sum", "plus"),
    ("src/core.rs", "src/lib.rs", "amount", "value"),
):
    with TemporaryDirectory() as root:
        work = Workspace(root)
        files = fixtures
        work.base.update({p: files[p] for p in (path, caller)})
        work.edits[path] = files[path].replace(before, after)
        work.edits[caller] = files[caller] + "\n"
        assert caller in str(contracts.dangling_calls(work)), path
        work.edits[caller] = files[caller].replace(before, after)
        assert not contracts.dangling_calls(work), path
print("Cross-file rename checks passed in TypeScript, JavaScript, Go and Rust.")

for ext in ("js", "ts"):
    idx = RepoIndex().update({
        "lib." + ext: "export function calc(x) { return x; }",
        "view." + ext: 'import {calc} from "./lib"; export function show(x) { '
                       'const result = calc(x); const later = () => calc(x); return result; }',
    })
    graph = idx.calls()
    target, = graph.lookup("calc")
    assert {s.name for s in graph.incoming[target]} == {"show", "show.later"}
print("Bound return values preserve the caller and nested arrow functions retain their own scope.")

# Verify ordinary typed calls on both sides of a migration using the installed grammars.
from cogbot import semantics
for path, caller, before, after, call, fixed in (
    ("ui/submit.ts", "ui/bar.ts", "n: number", "n: number, rate: number", "commit(4)", "commit(4, 2)"),
    ("core.go", "api.go", "x int", "x, rate int", "sum(x)", "sum(x, 2)"),
    ("src/core.rs", "src/lib.rs", "x: i32", "x: i32, rate: i32",
     "crate::core::amount(x)", "crate::core::amount(x, 2)"),
):
    with TemporaryDirectory() as folder:
        work = Workspace(folder)
        work.base.update({p: fixtures[p] for p in (path, caller)})
        work.edits[path] = fixtures[path].replace(before, after)
        issues = semantics.changed_calls(work)
        assert len(issues) == 1 and caller in issues[0] and "Expected 2" in issues[0], (path, issues)
        work.edits[caller] = fixtures[caller].replace(call, fixed)
        assert not semantics.changed_calls(work), caller
        work.base[path] = work.edits.pop(path)
        work.edits[caller] = fixtures[caller] + "\n"
        assert not semantics.changed_calls(work), "Pre-existing arity problem was reported"

with TemporaryDirectory() as folder:
    work = Workspace(folder)
    work.base.update({"amount.ts": "export function cents(n: number, rate?: number): number { return n; }",
                      "api.ts": 'import * as bill from "./amount"; export function price() {return bill.cents(2)}'})
    work.edits["api.ts"] = work.base["api.ts"].replace("cents(2)", "cents(2, 3)")
    assert not semantics.changed_calls(work)
    work.edits["api.ts"] = work.base["api.ts"].replace("cents(2)", "cents()")
    assert "Expected 1 to 2" in str(semantics.changed_calls(work))
    work.edits["api.ts"] = work.base["api.ts"].replace("cents(2)", "cents(...args)")
    assert not semantics.changed_calls(work)

for ext, header, assign, unused, used in (
    ("ts", "function f(n: number): number", "const a = lib.f(n);", "return n;", "return a * 2;"),
    ("js", "function f(n)", "let a = lib.f(n);", "return n;", "return a + 1;"),
    ("go", "func f(n int) int", "a := cost(n)", "return n", "return a + 1"),
    ("rs", "pub fn f(n: i32) -> i32", "let a = lib::f(n);", "n", "a + 1"),
):
    for value, expected in ((used, True), (unused, False)):
        source = header + " {\n" + assign + "\n" + value + "\n}"
        target = assign.split()[-1].split("(")[0]
        path = "api." + ext
        flow = semantics.native_flow(path, source, target)
        assert flow is expected, (source, flow, str(semantics.tree(path, source + "\n")))
print("Verified typed calls, migrations, optional and spread arguments, and wrapper result use.")
