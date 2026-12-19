"""Observable behavior for file, symbol and concept retrieval."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cogbot import focus, proposals, syntax
from cogbot.credentials import Keys
from cogbot.index import RepoIndex, pending_impact
from cogbot.shell import Session
from cogbot.tools import Tools
from cogbot.workspace import Workspace


class Knowledge(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name, body in {
            "src/billing.py": "# def decoy(): pass\ndef subtotal(price):\n    return price + 2\n",
            "src/handlers.py": "from billing import subtotal as pay\ndef handle(): return pay(4)",
            "src/main.py": "from handlers import handle\ndef serve(): return handle()",
            "tests/test_shop.py": "from main import serve\ndef test_shop(): assert serve()==7",
            "src/other.py": 'txt = "def subtotal(x):"\n',
            "src/vault.py": 'password = "redacted test only"\ndef hidden(): pass',
            "src/session.py": "def authenticate(): return True\n",
        }.items():
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(body)
        self.work = Workspace(self.root)
        self.idx = self.work.index()
        self.tools = Tools(self.work, "plan")

    def test_alias_and_three_hops(self):
        trace = self.idx.calls().trace("subtotal")
        self.assertIn("src/billing.py:2", trace)
        self.assertIn("src/handlers.py:2 handle", trace)
        self.assertIn("tests/test_shop.py:2 test_shop", trace)
        self.assertIn("tests/test_shop.py", self.idx.dependencies().describe("src/billing.py"))
        self.assertNotIn("other.py", trace)
        self.assertFalse(self.idx.calls().lookup("decoy"))

    def test_qualified_definition_and_decorators(self):
        idx = RepoIndex().update({"a.py": "class A:\n @staticmethod\n def run(): pass\nclass B:\n def run(self): pass"})
        self.assertEqual(idx.calls().lookup("a.py:A.run")[0].line, 2)
        self.assertIn("Multiple definitions", idx.calls().trace("run"))
        self.assertIn("B.run", idx.calls().trace("B.run"))

    def test_inferred_context_follows_both_directions(self):
        result = focus.snippets(self.work, "Fix handle")
        for piece in ("return price + 2", "return pay(4)", "return handle()", "assert serve()"):
            self.assertIn(piece, result)
        self.assertLessEqual(len(result), 5000)
        self.assertNotIn("vault", result)

    def test_explicit_symbol_context(self):
        prompt = focus.snippets(self.work, "Change subtotal in src/billing.py")
        self.assertIn("src/handlers.py", prompt)
        self.assertIn("tests/test_shop.py", prompt)
        self.assertEqual(focus.snippets(self.work, "Read ../outside.py"), "")

    def test_ambiguity_is_not_a_call_edge(self):
        src = {"a.py": "def run(): pass", "b.py": "def run(): pass",
               "use.py": "import a\nimport b\na.run()\n"}
        calls = RepoIndex().update(src).calls()
        self.assertIn("use.py:3", calls.trace("a.py:run"))
        self.assertNotIn("use.py:3", calls.trace("b.py:run"))
        self.assertIn("Multiple definitions", calls.trace("run"))

    def test_distinct_import_aliases(self):
        idx = RepoIndex().update({"a.py": "def run(): pass", "b.py": "def run(): pass",
                                 "use.py": "from a import run as first\nfrom b import run as second\nfirst()\nsecond()"})
        self.assertIn("use.py:3", idx.calls().trace("a.py:run"))
        self.assertNotIn("use.py:4", idx.calls().trace("a.py:run"))
        self.assertIn("use.py:4", idx.calls().trace("b.py:run"))

    def test_cyclic_imports_stop(self):
        src = {"a.py": "from b import beta\ndef alpha(): beta()",
               "b.py": "from a import alpha\ndef beta(): alpha()"}
        graph = RepoIndex().update(src)
        self.assertLess(len(graph.calls().trace("alpha")), 300)
        self.assertIn("beta", graph.calls().trace("alpha"))

    def test_changed_only_reparses_overlay(self):
        self.idx.calls()
        with patch("cogbot.syntax.parse", wraps=syntax.parse) as parse:
            self.work.index().calls()
            parse.assert_not_called()
            self.work.edit("src/handlers.py", "pay(4)", "0")
            trace = self.work.index().calls().trace("subtotal")
            self.assertEqual(parse.call_count, 1)
        self.assertNotIn("test_shop", trace)
        self.work.edits.clear()
        self.assertIn("test_shop", self.work.index().calls().trace("subtotal"))

    def test_removing_file_prunes_search_and_links(self):
        self.idx.calls()
        self.assertIn("session.py", self.idx.find("log in"))
        (self.root / "src/session.py").unlink()
        after = Workspace(self.root, previous=self.work).index()
        self.assertFalse(after.find("signin"))
        self.assertFalse(after.calls().lookup("authenticate"))

    def test_semantic_search_and_redaction(self):
        self.assertIn("src/session.py", self.idx.find("sign in"))
        self.assertIn("src/billing.py", self.idx.find("invoice"))
        for text in (self.idx.overview(), self.idx.find("password"), self.idx.search("hidden"),
                     self.idx.calls().trace("hidden")):
            self.assertNotIn("vault", text)
            self.assertNotIn("redacted", text)
        self.assertFalse(self.idx.find("zzzxxyy"))

    def test_semantic_declaration_after_long_preamble(self):
        text = "def early(): pass\n" + "# ignore\n"*900 + "def send_email(): return 8"
        self.work.base = {"lib.py": text}
        self.assertIn("send_email:902", self.work.index().find("deliver mail"))
        self.assertIn("return 8", focus.snippets(self.work, "deliver mail"))
        self.assertNotIn("early", focus.snippets(self.work, "deliver mail"))

    def test_matrix_and_portable_rank(self):
        corpus = {f"invoice{n}.py": f"def bill{n}(): return 'customer invoice total {n}'" for n in range(6)}
        idx = RepoIndex().update(corpus | {"other.py": "def unrelated(): pass"})
        ranked = idx.semantic.rank("payment")
        self.assertEqual(len(ranked), 6)
        with patch("cogbot.meaning.matrix_library", return_value=None):
            self.assertIn("invoice", idx.find("customer invoice"))

    def test_paths_and_aliases(self):
        idx = RepoIndex().update({
            "app/tsconfig.json": '{"compilerOptions":{"baseUrl":".","paths":{"@ui/*":["src/*"]}}}',
            "app/src/ui.ts": "export const ready = true",
            "app/site.ts": "import {ready} from '@ui/ui';",
            "other/unrelated.ts": "import {ready} from '@ui/ui';",
        })
        self.assertEqual(idx.dependencies().reverse["app/src/ui.ts"], {"app/site.ts"})

    def test_small_connected_scope(self):
        self.work.base = {"a.py": "def amount(x): return x", "b.py": "import a\ndef total(): return a.amount(1)"}
        self.assertEqual(proposals.local_scope(self.work, "Fix total"), ("a.py", "b.py"))
        self.work.base["c.py"] = "def unrelated(): pass"
        self.assertEqual(proposals.local_scope(self.work, "Fix total"), ())
        self.assertEqual(proposals.local_scope(self.work, "Fix ../total.py"), ())

    def test_numeric_ranges_are_not_paths(self):
        self.work.base = {"a.py": "def amount(x): return x", "b.py": "import a\ndef total(): return a.amount(1)"}
        for number in ("0..100", "-5..5", "1.25", "0..1."):
            prompt = "Fix total for " + number
            self.assertIn("a.py", focus.snippets(self.work, prompt))
            self.assertEqual(proposals.local_scope(self.work, prompt), ("a.py", "b.py"))
        self.assertEqual(focus.PATH.findall("Edit 0.8.py and lib/1.0.ts"), ["0.8.py", "lib/1.0.ts"])
        self.assertEqual(focus.snippets(self.work, "Fix total in ../outside.py"), "")

    def test_tools_read_only(self):
        for query, expected in (("trace:subtotal", "test_shop"), ("find:login", "session.py"),
                                ("map:", "src/billing.py")):
            data = self.tools.call("cog_index", {"query": query})
            self.assertIn(expected, json.loads(data)["result"])
        self.assertFalse(self.work.edits)

    def test_impact_of_rename_retains_original_callers_and_overlay(self):
        self.work.edit("src/billing.py", "def subtotal", "def reduced")
        result = pending_impact(self.work)
        self.assertIn("Removed or renamed src/billing.py:subtotal", result)
        self.assertIn("src/handlers.py:2", result)
        self.assertTrue(self.work.index().calls().lookup("reduced"))
        self.assertFalse(self.work.index().calls().lookup("subtotal"))
        self.work.edit("src/handlers.py", "subtotal", "reduced")
        self.assertNotIn("Check src/handlers.py", pending_impact(self.work))

    def test_impact_filters_unchanged_definitions(self):
        self.assertIn("No pending", pending_impact(self.work))
        self.work.edit("src/billing.py", "decoy", "ignored")
        self.assertNotIn("Check src/handlers.py", pending_impact(self.work))
        self.work.edit("src/billing.py", "price + 2", "price + 3")
        self.assertIn("Check src/handlers.py:2", pending_impact(self.work))

    def test_cli_offline(self):
        opts = SimpleNamespace(repo=self.root, mode="plan", no_save=True, keys=Keys(), model=None,
                               runtime="portable", provider="local", include_untracked=False, test=None)
        output = StringIO()
        with redirect_stdout(output), patch("cogbot.engine.request", side_effect=AssertionError):
            cli = Session(opts)
            cli.refresh()
            for command in ("/map", "/trace subtotal", "/find signin", "/impact src/billing.py"):
                cli.handle(command)
        for name in ("ast", "src/handlers.py:2", "session.py", "Indirect tests"):
            self.assertIn(name, output.getvalue())
