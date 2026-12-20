"""Paired, offline-inference coding evaluation. Run on disposable Ubuntu runners."""
import difflib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

CASES = {
    "dotenv": ("python-dotenv==1.0.1", "dotenv/parser.py",
        "Make parse_stream handle a single UTF-8 BOM at the beginning of a decoded .env stream. "
        "The first key must not include the BOM. Preserve BOM inside values and the original line numbers.",
        '''import io
from dotenv.parser import parse_stream
a,b=list(parse_stream(io.StringIO('\\ufeffA=1\\nB=x\\ufeffy\\n')))
assert (a.key,a.value,a.original.line)==('A','1',1)
assert (b.key,b.value,b.original.line)==('B','x\\ufeffy',2)
assert next(parse_stream(io.StringIO("export A='normal'"))).value=="normal"'''),
    "requests": ("requests==2.32.3", "requests/utils.py",
        "Teach get_encoding_from_headers to return utf-8 for application media types with a +json suffix "
        "such as application/problem+json. Match case-insensitively and respect explicit charset. "
        "Preserve text defaults and do not change unrelated binary or XML types.",
        '''from requests.utils import get_encoding_from_headers as enc
def f(m): return enc({"content-type":m})
assert (f("application/problem+json") or "").lower()=="utf-8"
assert (f("Application/LD+JSON") or "").lower()=="utf-8"
assert f("application/ld+json; charset=ascii")=="ascii"
assert f("application/json")=="utf-8"
assert f("text/plain")=="ISO-8859-1"
assert f("application/example+xml") is None
assert f("application/octet-stream") is None'''),
    "click": ("click==8.1.7", "click/types.py",
        "Extend BoolParamType.convert to accept enabled and disabled as true and false. "
        "Preserve case and surrounding whitespace normalization, existing values and errors for invalid tokens.",
        '''import click
for v in ["enabled"," Enabled ","YES","1",True]:
    assert click.BOOL.convert(v,None,None) is True
for v in ["disabled"," DISABLED ","off","0",False]:
    assert click.BOOL.convert(v,None,None) is False
try: click.BOOL.convert("sometimes",None,None)
except click.BadParameter: pass
else: raise AssertionError("invalid token accepted")'''),
    "packaging": ("packaging==24.2", ("packaging/version.py", "packaging/__init__.py"),
        "Add a public is_stable(text) function in version.py using the existing parse function. "
        "Return False for prereleases and development versions, True for final and post releases. "
        "Propagate invalid version errors. Re-export it from the package root.",
        """import packaging
from packaging import version
assert packaging.is_stable is version.is_stable
for v in ['1.2', '1.2.post1', '2!3.0+build']:
    assert packaging.is_stable(v) is True
for v in ['1.2a1', '1.2rc3','2.0.dev1']:
    assert packaging.is_stable(v) is False
try: packaging.is_stable('invalid')
except version.InvalidVersion: pass
else: raise AssertionError('expected invalid version')"""),
    "idna": ("idna==3.10", ("idna/core.py", "idna/__init__.py"),
        "In core.py add to_ascii(domain) using the existing encode function with UTS46 enabled. "
        "Return ASCII text, propagate invalid inputs. Re-export to_ascii from the package root.",
        """import idna
from idna import core
assert idna.to_ascii is core.to_ascii
assert idna.to_ascii('BÜCHER.de') == 'xn--bcher-kva.de'
assert idna.to_ascii('Example.ORG.') == 'example.org.'
assert idna.encode('example.org') == b'example.org'
try: idna.to_ascii('a..b')
except idna.IDNAError: pass
else: raise AssertionError('expected IDNAError')"""),
    "itsdangerous": ("itsdangerous==2.2.0", ("itsdangerous/encoding.py", "itsdangerous/__init__.py"),
        "In encoding.py add encode_text(value) accepting Unicode text and returning unpadded URL-safe "
        "base64 as ASCII text using base64_encode. Re-export encode_text from the package root.",
        """import itsdangerous as pkg
from itsdangerous import encoding
import base64
assert pkg.encode_text is encoding.encode_text
for v in ['', 'a', 'café', 'हैलो', '💡']:
    expected = base64.urlsafe_b64encode(v.encode()).rstrip(b'=').decode('ascii')
    assert pkg.encode_text(v) == expected
assert isinstance(encoding.base64_encode(b'a'),bytes)"""),
}
MODEL = os.getenv("COGBOT_BENCH_MODEL", "cogbench")
ROOT = Path(__file__).resolve().parents[2]


def cogbot(task):
    sys.path.insert(0, str(ROOT))
    from cogbot.shell import Session
    from cogbot.credentials import Keys
    from types import SimpleNamespace
    opts = SimpleNamespace(repo=Path.cwd(), include_untracked=False, keys=Keys(), mode="code", runtime="hermes", access="files",
                           provider=os.getenv("COGBOT_BENCH_PROVIDER", "ollama"), model=MODEL, port=11434, steps=7, no_save=True, test=None)
    cli = Session(opts)
    cli.refresh()
    cli.ask(task)
    if cli.work.edits:
        cli.work.apply()
    print(opts.usage.report())
    rows = list(opts.usage.rows.values())
    if rows and not any(row[5] for row in rows):
        print(json.dumps(dict(type="usage", usage=dict(input_tokens=sum(row[1] for row in rows),
                                                      output_tokens=sum(row[2] for row in rows)))))


def grade(repo, tests, deps):
    result = subprocess.run(["docker", "run", "--rm", "--network=none", "--read-only", "--cap-drop=ALL",
                             "--security-opt=no-new-privileges", "--memory=512m", "--pids-limit=32",
                             "--user=65534:65534", "-v", f"{repo}:/src:ro", "-v", f"{deps}:/deps:ro",
                             "-w", "/src", "-e", "PYTHONPATH=/deps", "python:3.12-slim",
                             "python", "-B", "-c", tests], capture_output=True, text=True, timeout=25)
    return result.returncode == 0, result.stderr[-450:]


def run(case):
    package, target, prompt, tests = CASES[case]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        deps = base / "deps"
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-compile",
                        "--target", str(deps), package], check=True)
        clean = base / "clean"
        clean.mkdir()
        shutil.move(str(deps / case), str(clean / case))
        passed, error = grade(clean, tests, deps)
        assert not passed and any(x in error for x in ("AssertionError", "BadParameter", "AttributeError")), error
        targets = [target] if isinstance(target, str) else list(target)
        original = {t: (clean / t).read_text() for t in targets}
        target = " and ".join(targets)
        prompt = f"Edit {target} in this working tree. {prompt} Make a minimal source change using your editing tools. Only edit that file. Do not run commands. Finish after editing."
        if len(targets) > 1:
            prompt = prompt.replace("Only edit that file.", "Only edit those two files.")
        print("TASK", package, prompt, flush=True)
        for name in sys.argv[2:] or ["cogbot", "claude"]:
            repo = base / name
            shutil.copytree(clean, repo)
            env = dict(os.environ, ANTHROPIC_AUTH_TOKEN="ollama", ANTHROPIC_BASE_URL="http://127.0.0.1:11434",
                       CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1",
                       DISABLE_AUTOUPDATER="1", NO_COLOR="1")
            if name == "cogbot":
                with zipfile.ZipFile(Path.home() / ".cogbot" / "cogbot.pyz") as z:
                    _, python = json.loads(z.read("runtime.json"))
                cmd = [python, "-I", str(Path(__file__).resolve()), "_cog", prompt]
            else:
                cmd = ["claude", "-p", "--model", MODEL, "--tools", "Read,Edit,Grep,Glob",
                       "--allowedTools", "Read,Edit,Grep,Glob", "--permission-mode", "acceptEdits",
                       "--max-turns", "7", "--output-format", "json", prompt]
            start = time.monotonic()
            try:
                result = subprocess.run(cmd, cwd=repo, env=env, timeout=300, capture_output=True,
                                        text=True, stdin=subprocess.DEVNULL)
                print("TRACE", name, result.stderr[-1500:], result.stdout[:1300], flush=True)
                status = result.returncode
            except subprocess.TimeoutExpired as exc:
                print("PARTIAL", (exc.stdout or b"")[-500:], (exc.stderr or b"")[-500:])
                status = "timeout"
            elapsed = round(time.monotonic() - start, 1)
            changed = []
            for path in targets:
                updated = (repo / path).read_text()
                if original[path] != updated:
                    changed.append(path)
                    diff = difflib.unified_diff(original[path].splitlines(), updated.splitlines(), n=1)
                    print("PATCH", path, "\n".join(diff)[:1000])
            success, error = grade(repo, tests, deps)
            out_of_scope = [str(f.relative_to(repo)) for f in repo.rglob("*") if f.is_file()
                            and str(f.relative_to(repo)) not in targets
                            and (not (clean / f.relative_to(repo)).exists()
                                 or f.read_bytes() != (clean / f.relative_to(repo)).read_bytes())]
            score = dict(package=package, agent=name, seconds=elapsed, status=status,
                         model=os.getenv("WEIGHTS", MODEL), changed=changed, extra=out_of_scope,
                         passed=success and changed == targets and not out_of_scope and status == 0, error=error)
            print("SCORE", json.dumps(score), flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "_cog":
        cogbot(sys.argv[2])
    else:
        run(sys.argv[1])
