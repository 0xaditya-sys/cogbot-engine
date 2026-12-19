"""Run third-party CLIs in disposable network-isolated containers beside Ollama."""
from pathlib import Path
import os
import subprocess
import tempfile
import time


def external(agent, repo, prompt, limit):
    cli = {
        "codex": ["codex", "exec", "--oss", "--local-provider", "ollama", "-m", "cogbench",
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
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=limit)
        return proc.returncode, proc.stdout
    except subprocess.TimeoutExpired as e:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=15)
        return "timeout", e.stdout or b""


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "lib.py").write_text("def inc(x): return x\n")
        start = time.monotonic()
        print(external(os.environ["CLIENT"], root, "Edit lib.py so inc adds one to x. Make the edit and stop.", 300))
        print("PILOT", time.monotonic()-start, (root / "lib.py").read_text())
