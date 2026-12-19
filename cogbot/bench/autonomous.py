"""End-to-end /auto smoke check. Separate from the frozen 50-ticket comparison."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import sys
from unittest.mock import patch
import zipfile
import subprocess

ROOT = Path(__file__).resolve().parents[2]
GOAL = ("Fix quote so the pricing function charges 3 cents per unit, treating negative quantities as zero. "
        "The quote API should return that charge plus a flat fee of 10 cents for nonempty orders only.")
CHECK = """from pricing import charge
from store import quote
for n, a, b in [(-8,0,0),(0,0,0),(1,3,13),(23,69,79)]:
    assert charge(n) == a, (n, charge(n), a)
    assert quote(n) == b, (n, quote(n), b)
"""


def evaluate():
    sys.path.insert(0, str(ROOT))
    from cogbot import jobs, runner
    from cogbot.credentials import Keys
    from cogbot.shell import Session

    with tempfile.TemporaryDirectory() as folder:
        project = Path(folder)
        (project/"pricing.py").write_text("def charge(n):\n    return n * 2\n")
        (project/"store.py").write_text("import pricing\ndef quote(n):\n    return pricing.charge(n)\n")
        opts = SimpleNamespace(repo=project, include_untracked=False, runtime="hermes", mode="code",
                               provider="ollama", model="cogbench", port=11434, steps=7, access="files",
                               test=["python", "-B", "-c", CHECK], keys=Keys(), no_save=False)
        chat = Session(opts)
        chat.refresh()
        initial = chat.work.base.copy()
        assert runner.execute(chat.work, opts.test, approved=True)[0] == 1

        def approve(details, word):
            # CI fixture only. Bind approval to this exact Docker command in the synthetic project.
            assert word == "auto" and chat.work.sandbox == "docker" and chat.work.root == project.resolve()
            assert runner.describe(chat.work, ["python", "-B", "-c", CHECK]) in details

        with patch.object(runner, "authorize", side_effect=approve):
            chat.handle("/auto " + GOAL)
        state = jobs.load(next(jobs.directory(chat.work).glob("*.json")))
        assert initial == {p.name: p.read_text() for p in project.iterdir()}
        assert state["edits"] == chat.work.edits
        code, _ = runner.execute(chat.work, opts.test, approved=True)
        assert state["test"] == code or (not chat.work.edits and state["test"] is None)
        assert state["status"] != "ready" or (code == 0 and all(r["met"] for r in state["review"]))
        print("AUTONOMY", json.dumps(dict(status=state["status"], passed=code == 0,
              files=sorted(state["edits"]), steps=len(state["plan"]), rounds=state["checks"],
              supported=sum(r["met"] for r in state["review"]), requirements=len(state["requirements"]))))


if __name__ == "__main__":
    if sys.argv[1:] == ["--evaluate"]:
        evaluate()
    else:
        with zipfile.ZipFile(Path.home() / ".cogbot" / "cogbot.pyz") as z:
            _, python = json.loads(z.read("runtime.json"))
        subprocess.run([python, "-I", "-X", "utf8", str(Path(__file__).resolve()), "--evaluate"], check=True)
