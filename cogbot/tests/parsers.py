"""Real package integration, executed by the installed private Python with -I."""
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
from cogbot.index import RepoIndex
from cogbot.meaning import matrix_library
from cogbot import focus
from types import SimpleNamespace

idx = RepoIndex().update({
    "ui/submit.ts": "export function saveItem(n: number): number { return n; }",
    "ui/bar.ts": 'import {saveItem as commit} from "./submit"; export const store = () => commit(4);',
    "ui/app.tsx": 'import {store} from "./bar"; export function App() { return <A x={store()} />; }',
    "web/lib.js": 'export function item() { return 1 }',
    "web/App.jsx": 'import {item} from "./lib"; export function Page() { return <B x={item()}/>; }',
    "core.go": "package main\nfunc sum(x int) int { return x }\n",
    "api.go": "package main\nfunc Total(x int) int { return sum(x) }\n",
    "src/core.rs": "pub fn amount(x: i32) -> i32 {x}",
    "src/lib.rs": "mod core; pub fn total(x: i32) -> i32 { crate::core::amount(x) }",
})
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
