"""Replay real public bug reports against pinned code. No upstream writes or model-visible grader."""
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
CASES = {
    "57": ("dab62bfbc9ac4cd9e5d558b38723d31d453c37da", "number.py",
           "metric(0) raises a math domain error. Calling it with zero should format zero without crashing.",
           "ValueError: math domain error",
           """assert float(h.metric(0)) == 0
assert float(h.metric(-0.0)) == 0
assert h.metric(1500, "V") == "1.50 kV"
assert h.metric(-1500, "V") == "-1.50 kV"
assert h.metric(2e8, "W") == "200 MW"
"""),
    "62": ("5553ff5308c363aeaa923362b11b7a8e299129f5", "number.py",
           "metric(math.nan) fails to convert NaN to an integer. The expected result is the string NaN.",
           "ValueError: cannot convert float NaN to integer",
           """assert h.metric(math.nan) == "NaN"
assert h.metric(float("nan")) == "NaN"
assert float(h.metric(0)) == 0
assert h.metric(1500, "V") == "1.50 kV"
assert h.metric(-1500, "V") == "-1.50 kV"
"""),
    "171": ("35e2d21b4b3030c03f106344cbdb851a2dbbbbb3", "time.py",
            "naturaldelta returns a day for a negative timedelta between two nearly simultaneous calls to "
            "datetime.now(). Such tiny differences should display as a moment.",
            "AssertionError",
            """from datetime import timedelta
assert h.naturaldelta(timedelta(microseconds=-1)) == "a moment"
assert h.naturaldelta(timedelta(microseconds=-40)) == "a moment"
assert h.naturaldelta(timedelta(microseconds=1)) == "a moment"
assert h.naturaldelta(timedelta(seconds=-2)) == "2 seconds"
assert h.naturaldelta(timedelta(days=1)) == "a day"
assert h.naturaldelta(timedelta(seconds=120)) == "2 minutes"
""")
}
HEADER = """import sys, math
from pathlib import Path
info=Path("/tmp/humanize-0.dist-info")
info.mkdir()
(info/"METADATA").write_text("Name: humanize\\nVersion: 0\\n")
sys.path.insert(0,"/tmp")
import humanize as h
"""


def evaluate(number):
    sys.path.insert(0, str(ROOT))
    from cogbot import issues, runner
    from cogbot.credentials import Keys
    from cogbot.shell import Session

    sha, target, report, failure, tests = CASES[number]
    src = ROOT / "upstream"
    actual = subprocess.check_output(["git", "-C", str(src), "rev-parse", "HEAD"], text=True).strip()
    if actual != sha:
        raise RuntimeError("Wrong issue revision")
    with tempfile.TemporaryDirectory() as folder:
        project = Path(folder)
        shutil.copytree(src / "src" / "humanize", project / "humanize", symlinks=True)
        opts = SimpleNamespace(repo=project, include_untracked=False, runtime="hermes", mode="code",
                               provider="ollama", model="cogbench", port=11434, steps=7, access="files",
                               test=None, keys=Keys(), no_save=True)
        chat = Session(opts)
        chat.refresh()
        command = ["python", "-B", "-c", HEADER + tests]
        code, output = runner.execute(chat.work, command, approved=True)
        if code != 1 or failure not in output:
            raise RuntimeError(f"Baseline did not reproduce: {output[-400:]}")
        print("REPRODUCED", number, failure, flush=True)
        started = time.monotonic()
        reproduction = {
            "57": "print(h.metric(0))",
            "62": 'actual=h.metric(math.nan)\nassert actual=="NaN", ("NaN input",actual)',
            "171": 'from datetime import timedelta\nactual=h.naturaldelta(timedelta(microseconds=-1))\nassert actual=="a moment", ("-1 microsecond", actual)'
        }[number]
        check = ["python", "-B", "-c", HEADER + reproduction]
        if runner.execute(chat.work, check, approved=True)[0] != 1:
            raise RuntimeError("Reproducer unexpectedly passed on the baseline")
        opts.test = check.copy()

        def approve(details, word):
            if (word != "verify" or chat.work.root != project.resolve() or chat.work.sandbox != "docker"
                    or runner.describe(chat.work, check) not in details):
                raise ValueError("Unexpected authorization request")

        with patch.object(runner, "authorize", side_effect=approve):
            issues.propose(chat, report, verify=True)
        files = sorted(chat.work.edits)
        outcome = "unchanged" if not files else "out-of-scope"
        if files == ["humanize/" + target]:
            code, output = runner.execute(chat.work, command, approved=True)
            outcome = "failed" if code else "pass"
        print("ISSUE", json.dumps(dict(number=number, sha=sha, model=os.environ["WEIGHTS"],
                                        seconds=round(time.monotonic()-started, 1),
                                        files=files, result=outcome)))


if __name__ == "__main__":
    if sys.argv[1:] == ["--evaluate"]:
        evaluate(os.environ["NUMBER"])
    else:
        with zipfile.ZipFile(Path.home() / ".cogbot" / "cogbot.pyz") as z:
            _, python = json.loads(z.read("runtime.json"))
        try:
            subprocess.run([python, "-I", "-X", "utf8", str(Path(__file__).resolve()), "--evaluate"],
                           check=True, timeout=1200)
        except subprocess.TimeoutExpired:
            number = os.environ["NUMBER"]
            print("ISSUE", json.dumps(dict(number=number, sha=CASES[number][0],
                  model=os.environ["WEIGHTS"], seconds=1200, files=[], result="timeout")))
