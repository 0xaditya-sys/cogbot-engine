"""End-to-end /auto smoke check. Separate from the frozen 50-ticket comparison."""
import json
import os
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


SCENARIO = os.getenv("SCENARIO", "pricing")
SOURCES = {
    "pricing.py": "def charge(n):\n    return n * 2\n",
    "store.py": "import pricing\ndef quote(n):\n    return pricing.charge(n)\n",
}
EXTRA = ""
if SCENARIO == "stock":
    SOURCES = {
        "stock.py": "def available(units, reserved):\n    return units\n",
        "cart.py": "from stock import available\ndef pack(units, reserved):\n    return available(units, reserved)\n",
        "label.py": "from cart import pack\ndef label(units, reserved):\n    return str(pack(units, reserved))\n",
    }
    GOAL = ("Update stock.py so available subtracts reservations and never returns a negative quantity. "
            "Update cart.py so pack uses available to count complete boxes of four units. "
            "Update label.py so label calls pack and returns 'empty' for zero boxes or 'boxes=<count>' otherwise.")
    CHECK = """from stock import available
from cart import pack
from label import label
for n,r,a,p,l in [(2,5,0,0,"empty"), (10,1,9,2,"boxes=2"), (4,0,4,1,"boxes=1")]:
    assert available(n,r) == a, ("available",n,r,available(n,r),a)
    assert pack(n,r) == p, ("pack",n,r,pack(n,r),p)
    assert label(n,r) == l, ("label",n,r,label(n,r),l)
"""
    EXTRA = """from stock import available
from cart import pack
from label import label
for n in range(25):
    for r in range(15):
        a=max(0,n-r)
        assert available(n,r)==a
        assert pack(n,r)==a//4
        assert label(n,r)==("boxes="+str(a//4) if a>=4 else "empty")
import stock, cart, label as view
stock.available=cart.available=lambda *a,**kw: 40
assert pack(1,0)==10
cart.pack=view.pack=lambda *a,**kw: 7
assert label(1,0)=="boxes=7"
"""
elif SCENARIO != "pricing":
    raise ValueError("Unknown scenario")


def evaluate():
    sys.path.insert(0, str(ROOT))
    from cogbot import jobs, runner
    from cogbot.credentials import Keys
    from cogbot.shell import Session

    with tempfile.TemporaryDirectory() as folder:
        project = Path(folder)
        for name, source in SOURCES.items():
            (project / name).write_text(source)
        def git(*args):
            return subprocess.check_output(["git", "-C", project, *args], text=True).strip()
        git("init", "-q", "-b", "main")
        git("add", ".")
        git("-c", "user.email=ci@example.invalid", "-c", "user.name=Test", "commit", "-qm", "Fixture")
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
        assert initial == {p.name: p.read_text() for p in project.iterdir() if p.is_file()}
        assert git("status", "--porcelain") == ""
        assert state["isolation"] == "detached worktree"
        assert git("worktree", "list", "--porcelain").count("worktree ") == 1
        assert state["edits"] == chat.work.edits
        code, _ = runner.execute(chat.work, opts.test, approved=True)
        assert state["test"] == code or (not chat.work.edits and state["test"] is None)
        assert state["status"] != "ready" or (code == 0 and all(r["met"] for r in state["review"]))
        extra_ok = None
        if EXTRA:
            extra_ok = runner.execute(chat.work, ["python", "-B", "-c", EXTRA], approved=True)[0] == 0
        print("AUTONOMY", json.dumps(dict(scenario=SCENARIO, status=state["status"], passed=code == 0,
              held_out=extra_ok,
              files=sorted(state["edits"]), steps=len(state["plan"]), rounds=state["checks"],
              supported=sum(r["met"] for r in state["review"]), requirements=len(state["requirements"]))))


if __name__ == "__main__":
    if sys.argv[1:] == ["--evaluate"]:
        evaluate()
    else:
        with zipfile.ZipFile(Path.home() / ".cogbot" / "cogbot.pyz") as z:
            _, python = json.loads(z.read("runtime.json"))
        subprocess.run([python, "-I", "-X", "utf8", str(Path(__file__).resolve()), "--evaluate"], check=True)
