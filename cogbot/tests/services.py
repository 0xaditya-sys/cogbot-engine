"""Live local infrastructure checks for the Linux CI runner."""
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cogbot import lsp, runner, engine
from cogbot.credentials import Keys
from cogbot.shell import Session


with tempfile.TemporaryDirectory() as project:
    root = Path(project)
    source = root / "calc.py"
    source.write_text("def double(x): return x\n")
    (root / "main.cpp").write_text("int doubleIt(int x) {return x * 2;}\nint main() {return doubleIt(2);}\n")
    (root / "check.py").write_text("from calc import double\nassert double(4) == 8\n")
    opts = SimpleNamespace(repo=root, include_untracked=False, keys=Keys(), mode="code", runtime="portable",
                           provider="local", model="simulator", port=1234, steps=3, no_save=True,
                           test=["python", "check.py"])
    chat = Session(opts)
    chat.refresh()
    command = ["python", "-c", """import os, socket
assert os.getuid() != 0 and os.listdir('/sys/class/net') == ['lo']
assert not os.environ.get('GITHUB_TOKEN')
assert not os.access('/usr', os.W_OK)
open('created.txt','w').write('temporary')
print('sandbox ok')"""]
    code, result = runner.execute(chat.work, command, approved=True)
    assert code == 0 and "sandbox ok" in result and not (root / "created.txt").exists(), result
    print("Docker command ran as non-root, with loopback only and disposable storage.")

    def model(tools, opts, task):
        assert "AssertionError" in task and opts.repairing
        assert "cog_test" not in tools.schemas and not tools.server
        tools.work.edit("calc.py", "return x", "return x * 2")
        return "Proposed fix."

    with patch.object(runner, "authorize") as approval, patch.object(engine, "portable", side_effect=model) as agent:
        chat.handle("/fix 2")
        assert agent.call_count == 1 and approval.call_count == 1
    assert "x * 2" not in source.read_text()
    assert runner.execute(chat.work, opts.test, approved=True)[0] == 0
    print("Failed test, proposed edit and Docker retest passed.")
    binary = shutil.which("clangd")
    assert binary
    server = [binary, "--background-index=0"]
    symbols = lsp.query(chat.work, server, "symbols", "main.cpp")
    assert "doubleIt" in symbols, symbols
    pid = lsp.ACTIVE.proc.pid
    definition = lsp.query(chat.work, server, "definition", "main.cpp", 2, 23)
    assert "main.cpp" in definition, definition
    assert pid == lsp.ACTIVE.proc.pid
    lsp.close()
    print("Live clangd symbol and definition lookup passed.")

    chat.handle("/discard")
    def iteration(tools, opts, task):
        assert opts.repairing and tools.files_only and "cog_test" not in tools.schemas
        original = not tools.work.edits
        previous = "return x" if original else "return x + 1"
        replacement = "return x + 1" if original else "return x * 2"
        if not original:
            assert "AssertionError" in task
        result = tools.call("cog_batch", {"edits":[dict(path="calc.py", old=previous, new=replacement)]})
        assert "Staged" in result, result
        return "Proposed fix."

    with patch.object(runner, "authorize") as approval, patch.object(engine, "portable", side_effect=iteration), \
            patch.object(runner, "execute", wraps=runner.execute) as test_runs:
        chat.handle("/solve Correct the double function")
        assert test_runs.call_count == 3 and approval.call_count == 1
    assert "x * 2" in chat.work.edits["calc.py"] and "x * 2" not in source.read_text()
    assert runner.execute(chat.work, opts.test, approved=True)[0] == 0
    print("Approved solve, failed first attempt, corrective batch and live Docker retest passed.")

    chat.handle("/discard")
    opts.no_save = False
    chat.refresh(force=True)

    def autonomous(tools, opts, task):
        if "Plan the implementation" in task:
            return '[{"ids":[1],"action":"Fix double","check":"Returns twice its input","files":["calc.py"]}]'
        if "Independently review" in task:
            return '[{"id":1,"met":true,"reason":"Doubled","path":"calc.py","evidence":"def double(x): return x * 2"}]'
        return iteration(tools, opts, task)

    with patch.object(runner, "authorize") as approval, patch.object(engine, "portable", side_effect=autonomous), \
            patch.object(runner, "execute", wraps=runner.execute) as execute:
        chat.handle("/auto Fix double in calc.py")
        assert execute.call_count == 3 and approval.call_count == 1
    from cogbot import jobs
    state = jobs.load(next(jobs.directory(chat.work).glob("*.json")))
    assert state["status"] == "ready" and state["test"] == 0, state
    assert "x * 2" not in source.read_text()
    print("Autonomous Docker failure, repair, independent review and retest passed.")


# A scripted provider makes the regression sequence deterministic. Docker and
# the repair loop are real. The last turn must see the restored producer.
with tempfile.TemporaryDirectory() as project:
    root = Path(project)
    (root / "fees.py").write_text("def cost(n): return n\n")
    (root / "cart.py").write_text("import fees\ndef total(n): return fees.cost(n)\n")
    (root / "test_cart.py").write_text("""import unittest
import cart, fees

class Bill(unittest.TestCase):
    def test_cost(self):
        self.assertEqual(fees.cost(4), 8)
    def test_total(self):
        self.assertEqual(cart.total(4), 9)
""")
    opts.repo, opts.no_save = root, True
    opts.test = ["python", "-B", "-m", "unittest", "discover"]
    chat = Session(opts)
    chat.refresh()
    turns = []

    def fix_bill(tools, opts, task):
        turns.append(task)
        if len(turns) == 1:
            update = dict(path="fees.py", old="return n", new="return n * 2")
        elif len(turns) == 2:
            update = dict(path="fees.py", old="return n * 2", new="return 0")
        else:
            assert "Restored" in task and "test_cost" in task, task
            assert "return n * 2" in tools.work.edits["fees.py"]
            update = dict(path="cart.py", old="return fees.cost(n)", new="return fees.cost(n) + 1")
        assert "Staged" in tools.call("cog_batch", {"edits": [update]})
        return "Proposed change."

    with patch.object(runner, "authorize") as approval, patch.object(engine, "portable", side_effect=fix_bill), \
            patch.object(runner, "execute", wraps=runner.execute) as checks:
        assert runner.repair(chat, "3")
        assert len(turns) == 3 and checks.call_count == 4 and approval.call_count == 1
    assert set(chat.work.edits) == {"cart.py", "fees.py"}
    assert all((root / path).read_text() == content for path, content in chat.work.base.items())
    print("Docker confirmed repair rollback, a coordinated two-file fix and untouched project sources.")

# A single isolated shell must preserve both process state and interactive stdin.
from cogbot.terminal import Terminal
from cogbot.workspace import Workspace
import time
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp)/"note").write_text("before")
    with patch.object(runner, "authorize") as consent:
        shell = Terminal(Workspace(tmp))
    consent.assert_called_once()
    try:
        shell.send("mkdir sub && cd sub && export LABEL=hello")
        shell.send('read WORD; echo "$LABEL/$WORD"; echo changed > ../note')
        shell.send("world")
        shell.send("cat ../note")
        shell.send(r"printf '\033[31mred\033[0m\n'", raw=True)
        shell.send("\r", raw=True)
        for _ in range(100):
            result = shell.view()["output"]
            if "hello/world" in result and "changed\n" in result and "\x1b[31mred\x1b[0m" in result:
                break
            time.sleep(.1)
        assert "hello/world" in result and "changed\n" in result, result
        assert "\x1b[31mred\x1b[0m" in shell.view()["raw"]
        assert "\r" not in result and "\r" in shell.view()["raw"]
        assert (Path(tmp)/"note").read_text() == "before"
    finally:
        shell.close()
    print("Persistent Docker shell and interactive stdin passed.")
