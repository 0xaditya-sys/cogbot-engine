"""Client-only telemetry. Missing provider counters stay null, including on timeout."""
import json
import os
from pathlib import Path
import subprocess
import threading


def tokens(agent, trace):
    pairs = []
    for line in trace.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        if (agent, kind) in (("codex", "turn.completed"), ("claude", "result"), ("cogbot", "usage")):
            u = event.get("usage") or {}
            if "input_tokens" in u and "output_tokens" in u:
                pairs.append((u["input_tokens"] + u.get("cache_read_input_tokens", 0)
                              + u.get("cache_creation_input_tokens", 0), u["output_tokens"]))
        if agent == "opencode" and kind == "step_finish":
            u = event.get("part", {}).get("tokens") or {}
            if "input" in u and "output" in u:
                cache = u.get("cache") or {}
                pairs.append((u["input"] + cache.get("read", 0) + cache.get("write", 0),
                              u["output"] + u.get("reasoning", 0)))
    if pairs and all(type(n) is int and n >= 0 for pair in pairs for n in pair):
        return [sum(column) for column in zip(*pairs)]
    return [None, None]


def rss(pid):
    # Linux guest/process tree RSS, not the Ollama server or Docker daemon.
    todo, seen, total = [pid], set(), 0
    while todo:
        current = todo.pop()
        if current in seen:
            continue
        seen.add(current)
        proc = Path('/proc') / str(current)
        try:
            total += int((proc / 'statm').read_text().split()[1]) * os.sysconf('SC_PAGE_SIZE')
            for child in proc.glob('task/*/children'):
                todo.extend(map(int, child.read_text().split()))
        except (OSError, ValueError, IndexError):
            continue
    return total // 1024


def measured(cmd, limit, container=None, **kwargs):
    done = threading.Event()
    peak = 0
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kwargs) as proc:
        def sample():
            nonlocal peak
            pid = proc.pid if not container else 0
            while not done.wait(.25):
                if not pid:
                    try:
                        result = subprocess.run(['docker', 'inspect', '-f', '{{.State.Pid}}', container],
                                                capture_output=True, timeout=3)
                        pid = int(result.stdout)
                    except (ValueError, subprocess.TimeoutExpired, OSError):
                        continue
                if pid:
                    peak = max(peak, rss(pid))
        thread = threading.Thread(target=sample, daemon=True)
        thread.start()
        try:
            output, _ = proc.communicate(timeout=limit)
            status = proc.returncode
        except subprocess.TimeoutExpired:
            proc.kill()
            output, _ = proc.communicate()
            if container:
                subprocess.run(['docker', 'rm', '-f', container], capture_output=True, timeout=15)
            status = 'timeout'
        finally:
            done.set()
            thread.join()
    return status, output, peak or None
