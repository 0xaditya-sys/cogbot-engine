"""Run /auto on two pinned upstream maintenance tasks with withheld regressions."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
TRIALS = {
    "click": (
        "874ca2bc1c30d93a4ac6e36a15ed685eafe89097",
        ["click/types.py"],
        "Update click/types.py so BoolParamType.convert accepts enabled and disabled as boolean values. "
        "Keep case folding, whitespace handling, existing tokens and errors for invalid tokens.",
        "import click\nassert click.BOOL.convert('enabled', None, None) is True",
        "BadParameter",
        """import click
for word in ("TRUE", "enabled", " Enabled ", "1", "yes", "on", True):
    assert click.BOOL.convert(word, None, None) is True
for word in ("0", "DISABLED", " disabled ", "off", False):
    assert click.BOOL.convert(word, None, None) is False
try:
    click.BOOL.convert("disabling", None, None)
except click.BadParameter:
    pass
else:
    raise AssertionError
"""),
    "packaging": (
        "d8e3b31b734926ebbcaff654279f6855a73e052f",
        ["packaging/__init__.py", "packaging/version.py"],
        "Update packaging/version.py to add is_stable(text) using parse, returning False for prereleases "
        "and development versions and True for final and post releases, propagating invalid version errors. "
        "Update packaging/__init__.py to re-export is_stable from version.",
        "import packaging\nassert packaging.is_stable('2.0') is True",
        "AttributeError",
        """import packaging
from packaging import version
assert packaging.is_stable is version.is_stable
for value in ("1.2", "1.2.post1", "2!3.0+local", "v1.0"):
    assert packaging.is_stable(value) is True
for value in ("1.2a1", "1.2rc3", "2.0.dev1", "3.0b2.post1"):
    assert packaging.is_stable(value) is False
try:
    packaging.is_stable("not-a-version")
except version.InvalidVersion:
    pass
else:
    raise AssertionError
"""),
}


def evaluate(name):
    sys.path.insert(0, str(ROOT))
    from cogbot import jobs, native, runner
    from cogbot.credentials import Keys
    from cogbot.shell import Session
    sha, expected, goal, repro, failure, hidden = TRIALS[name]
    src = ROOT / "upstream"
    if subprocess.check_output(["git", "-C", src, "rev-parse", "HEAD"], text=True).strip() != sha:
        raise ValueError("Unexpected upstream revision")
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        shutil.copytree(src / "src" / name, root / name, symlinks=True)
        command = ["python", "-B", "-c", repro]
        opts = SimpleNamespace(repo=root, include_untracked=False, runtime="hermes", mode="code",
                               provider="ollama", model="cogbench", port=11434, steps=7, access="files",
                               test=command.copy(), keys=Keys(), no_save=False)
        session = Session(opts)
        session.refresh()
        snapshot = jobs.snapshot(session.work)
        code, out = runner.execute(session.work, command, approved=True)
        if code != 1 or failure not in out:
            raise ValueError("Baseline did not reproduce: " + out[-500:])

        def approve(details, word):
            if (word != "auto" or session.work.root != root.resolve() or session.work.sandbox != "docker"
                    or opts.test != command or runner.describe(session.work, command) not in details):
                raise ValueError("Unexpected test approval")

        with patch.object(runner, "authorize", side_effect=approve):
            try:
                session.handle("/auto " + goal)
            except native.IncompleteResponse:
                return dict(result="incomplete", status="paused")
        state = jobs.load(next(jobs.directory(session.work).glob("*.json")))
        session.work.edits = {}
        session.refresh(force=True)
        if jobs.snapshot(session.work) != snapshot:
            raise ValueError("Source was modified")
        jobs.restore(session.work, opts, state)
        changed = sorted(session.work.edits)
        if changed != expected:
            return dict(result="scope" if changed else "unchanged", files=changed, status=state["status"])
        code, _ = runner.execute(session.work, ["python", "-B", "-c", repro + "\n" + hidden], approved=True)
        return dict(result="failed" if code else "pass", status=state["status"], files=changed,
                    checks=state["checks"])


if __name__ == "__main__":
    name = os.environ["PACKAGE"]
    if sys.argv[1:] == ["--evaluate"]:
        print("OUTCOME", json.dumps(evaluate(name)))
    else:
        with zipfile.ZipFile(Path.home() / ".cogbot" / "cogbot.pyz") as z:
            _, python = json.loads(z.read("runtime.json"))
        start = time.monotonic()
        try:
            p = subprocess.run([python, "-I", "-X", "utf8", str(Path(__file__).resolve()), "--evaluate"],
                               timeout=1200, stdout=subprocess.PIPE, text=True, check=True)
            result = json.loads(p.stdout.strip().splitlines()[-1].removeprefix("OUTCOME "))
        except subprocess.TimeoutExpired:
            result = {"result": "timeout"}
        print("UPSTREAM", json.dumps(dict(result, package=name, sha=TRIALS[name][0],
              model=os.environ["WEIGHTS"], seconds=round(time.monotonic()-start, 1))))
