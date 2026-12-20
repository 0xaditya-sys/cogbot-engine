"""Run third-party CLIs in disposable network-isolated containers beside Ollama."""
from pathlib import Path
import os
import subprocess
import tempfile
import time
import sys
import zipfile
import json
import stat
from metrics import tokens, measured
from extension import CASES, NEW
from tickets import project as render, grader


def project(case, fixed=False):
    return render(case, fixed, cohort=NEW if case in NEW else None)


def external(agent, repo, prompt, limit):
    cli = {
        "opencode": ["opencode", "run", "--model", "bench/cogbench", "--format", "json", prompt],
        "codex": ["codex", "exec", "-m", "cogbench", "-c", 'model_provider="bench"',
                  "-c", 'model_providers.bench={name="Ollama",base_url="http://127.0.0.1:11434/v1",wire_api="responses"}',
                  "--skip-git-repo-check", "--sandbox", "danger-full-access", "--json", prompt],
        "claude": ["claude", "-p", "--model", "cogbench", "--tools", "Read,Edit,Write,Grep,Glob",
                   "--allowedTools", "Read,Edit,Write,Grep,Glob", "--permission-mode", "acceptEdits",
                   "--output-format", "json", prompt],
    }
    # Outer sandbox is the boundary. No host commands, checkout, credentials or external network.
    name = f"client-{os.getpid()}"
    cmd = ["docker", "run", "--name", name, "--rm", "--network=container:model", "--read-only",
           "--tmpfs", "/tmp:rw,exec,size=512m", "--cap-drop=ALL", "--security-opt=no-new-privileges",
           "--user", f"{os.getuid()}:{os.getgid()}", "--pids-limit=192", "--memory=2g",
           "-v", f"{repo}:/task:rw", "clients", "sh", "-ec", 'mkdir -p "$CODEX_HOME"; exec "$@"',
           "start", *cli[agent]]
    if agent == "codex":
        cmd[2:2] = ["--tmpfs", "/profile:exec,mode=1777,size=128m", "-e", "CODEX_HOME=/profile/codex"]
    if agent == "opencode":
        config = dict(autoupdate=False, share="disabled", enabled_providers=["bench"],
                      model="bench/cogbench", small_model="bench/cogbench",
                      provider={"bench": dict(npm="@ai-sdk/openai-compatible", name="Ollama",
                                              options={"baseURL": "http://127.0.0.1:11434/v1", "apiKey": "ollama"},
                                              models={"cogbench": {"name": "cogbench",
                                                     "limit": {"context": 65536, "output": 1536}}})},
                      permission={"edit": "allow", "bash": "deny", "external_directory": "deny"})
        cmd[2:2] = ["-e", "OPENCODE_CONFIG_CONTENT=" + json.dumps(config),
                    "-e", "OPENCODE_DISABLE_AUTOUPDATE=1", "-e", "OPENCODE_DISABLE_MODELS_FETCH=1",
                    "-e", "OPENCODE_DISABLE_DEFAULT_PLUGINS=1", "-e", "OPENCODE_DISABLE_LSP_DOWNLOAD=1"]
    return measured(cmd, limit, name)


ENVIRONMENTS = {
    "py": ("python:3.12-slim", "python -B verify.py"),
    "ts": ("tsjudge", "tsc --allowImportingTsExtensions --target es2022 --module nodenext --noEmit --strict verify.ts && node --experimental-strip-types verify.ts"),
    "mjs": ("node:22-bookworm-slim", "node verify.mjs"),
    "rs": ("rust:1.87-slim", "rustc -Awarnings --edition 2021 verify.rs -o /tmp/check && /tmp/check"),
    "go": ("golang:1.24-bookworm", "GOCACHE=/tmp/cache go run core.go api.go verify.go"),
}
LIMIT = 300


def grade(case, files):
    image, command = ENVIRONMENTS[case.ext]
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        folder.chmod(0o755)
        for name, body in {**files, "verify." + case.ext: grader(case)}.items():
            (folder / name).write_text(body)
            (folder / name).chmod(0o644)
        args = ["docker", "run", "--rm", "--network=none", "--read-only", "--cap-drop=ALL",
                "--security-opt=no-new-privileges", "--user=65534:65534", "--memory=1600m",
                "--pids-limit=192", "--tmpfs", "/tmp:exec,size=768m", "-e", "HOME=/tmp",
                "-v", f"{folder}:/src:ro", "-w", "/src", image, "sh", "-ec", command]
        try:
            result = subprocess.run(args, capture_output=True, timeout=60)
        except subprocess.TimeoutExpired:
            return False, "grader timeout"
        return result.returncode == 0, (result.stderr+result.stdout).decode(errors="replace")[-800:]


def validate(case):
    ok, err = grade(case, project(case))
    if ok or not any(s in err for s in ("AssertionError", "mismatch", "panicked", "assertion")):
        raise RuntimeError((case.name, "bad baseline", err))
    ok, err = grade(case, project(case, True))
    if not ok:
        raise RuntimeError((case.name, "bad reference", err))
    print("VERIFIED", case.language, case.name, flush=True)


def local(repo, prompt):
    with zipfile.ZipFile(Path.home() / ".cogbot" / "cogbot.pyz") as z:
        _, python = json.loads(z.read("runtime.json"))
    return measured([python, "-I", str(Path(__file__).resolve().with_name("run.py")), "_cog", prompt],
                    LIMIT, cwd=repo, stdin=subprocess.DEVNULL)


def score(case, root, original, status):
    names = sorted(p.name for p in root.iterdir())
    if names != sorted(original):
        return [], "scope"
    updated = {}
    for path in names:
        entry = root / path
        info = entry.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 64000 or info.st_nlink != 1:
            return [], "scope"
        try:
            updated[path] = entry.read_text()
        except UnicodeError:
            return [], "invalid"
    changed = [p for p in original if updated[p] != original[p]]
    if status == "timeout":
        return changed, "timeout"
    if status:
        return changed, "client_error"
    if not changed:
        return [], "unchanged"
    ok, error = grade(case, updated)
    if not ok:
        print("GRADER", repr(error[-350:]))
        return changed, "failed"
    return changed, "pass"


def evaluate(index, agent):
    case = CASES[index]
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        original = project(case)
        for path, body in original.items():
            (root / path).write_text(body)
        start = time.monotonic()
        status, trace, peak = local(root, case.prompt) if agent == "cogbot" else external(agent, root, case.prompt, LIMIT)
        elapsed = round(time.monotonic()-start, 1)
        inp, out = tokens(agent, trace)
        if status and status != "timeout":
            print("CLIENT ERROR", repr(trace[-500:]), flush=True)
        changed, outcome = score(case, root, original, status)
        print("SCORE", json.dumps(dict(id=index, task=case.name, language=case.language,
              agent=agent, model=os.environ["WEIGHTS"], seconds=elapsed, exit=status,
              changed=changed, result=outcome, input_tokens=inp, output_tokens=out, peak_rss_kib=peak)), flush=True)


if __name__ == "__main__":
    first = int(sys.argv[1])
    for index in range(first, first+int(sys.argv[2])):
        if os.environ.get("CLIENT") == "validate":
            validate(CASES[index])
        else:
            evaluate(index, os.environ["CLIENT"])
