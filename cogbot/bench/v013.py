"""Validate and summarize the complete 100-ticket x two-model x four-client matrix."""
import argparse
from collections import Counter
from itertools import product
import json
import math
import re
from pathlib import Path
from statistics import median

from extension import CASES
from report import MODELS, RESULTS, passed

CLIENTS = ("cogbot", "opencode", "codex", "claude")
METRICS = ("input_tokens", "output_tokens", "peak_rss_kib")


def validate(rows):
    expected = set(product(CLIENTS, MODELS, range(100)))
    for row in rows:
        if set(row) - {"agent", "model", "id", "task", "language", "seconds", "changed", "exit",
                       "result", "run", "artifact", *METRICS}:
            raise ValueError("Unexpected trial fields")
        key = row["agent"], row["model"], row["id"]
        if type(row["id"]) is not int or key not in expected:
            raise ValueError(f"Unexpected or duplicate trial {key}")
        expected.remove(key)
        task = CASES[row["id"]]
        if (row["task"], row["language"]) != (task.name, task.language):
            raise ValueError(f"Unexpected task {key}")
        seconds, status, exit_code = row["seconds"], row["result"], row["exit"]
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0:
            raise ValueError(f"Invalid timing {key}")
        paths = row["changed"]
        if (not isinstance(paths, list) or len(paths) != len(set(paths))
                or not set(paths) <= {"api."+task.ext, "core."+task.ext}):
            raise ValueError(f"Invalid edit list {key}")
        if (status not in RESULTS or (type(exit_code) is not int and exit_code != "timeout")
                or (status == "timeout") != (exit_code == "timeout") and status not in ("invalid", "scope")
                or status == "client_error" and not exit_code
                or status in ("pass", "failed", "unchanged") and exit_code != 0
                or status in ("pass", "failed") and not paths
                or status == "unchanged" and paths
                or status == "pass" and task.public and len(paths) != 2):
            raise ValueError(f"Inconsistent score {key}")
        for name in METRICS:
            if row[name] is not None and (type(row[name]) is not int or row[name] < 0):
                raise ValueError(f"Invalid counter {key} {name}")
    if expected:
        raise ValueError(f"Missing {len(expected)} trials")


def collect(root, runs):
    results = []
    for agent in CLIENTS:
        run = runs[agent]
        groups = set()
        for folder in sorted((root / str(run)).glob("trials-" + agent + "-*")):
            if not re.fullmatch("trials-" + agent + "-[0-9]+", folder.name):
                raise ValueError("Unexpected artifact name")
            shard = [json.loads(line) for line in (folder/"trials.jsonl").read_text().splitlines()]
            if not shard:
                raise ValueError("Empty shard")
            first = shard[0]["id"]
            model = shard[0]["model"]
            if (first % 10 or [row["id"] for row in shard] != list(range(first, first+10))
                    or any((row["agent"], row["model"]) != (agent, model) for row in shard)
                    or (model, first) in groups):
                raise ValueError(f"Mixed or duplicate shard {folder}")
            groups.add((model, first))
            results.extend(dict(row, run=run, artifact=folder.name) for row in shard)
    validate(results)
    return sorted(results, key=lambda r: (r["agent"], r["model"], r["id"]))


def metric(rows, name, factor=1):
    values = [row[name]/factor for row in rows if row[name] is not None]
    return f"{median(values):.1f} ({len(values)})" if values else "n/a"


def report(rows):
    validate(rows)
    lines = ["# Cogbot 0.13 evaluation", "",
             "Each client attempted the same 100 tasks with each of two local models. "
             "The first 50 are the existing suite. Tasks 51–100 are the new cohort. "
             "Both cohorts include two-file tasks. Timeouts count as misses.", "",
             "| Client | Model | Pass | Existing | New | Two files | Timeouts | Client errors | Median s |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for agent in CLIENTS:
        for model in (*MODELS, "combined"):
            group = [r for r in rows if r["agent"] == agent and model in (r["model"], "combined")]
            old = [r for r in group if r["id"] < 50]
            new = [r for r in group if r["id"] >= 50]
            multi = [r for r in group if CASES[r["id"]].public]
            counts = Counter(r["result"] for r in group)
            ratios = " | ".join(f"{passed(g)}/{len(g)}" for g in (group, old, new, multi))
            lines.append(f"| {agent} | {model} | {ratios} | {counts['timeout']} | {counts['client_error']} | "
                         f"{median(r['seconds'] for r in group):.1f} |")
    lines.extend(["", "## Resource use", "",
                  "Medians with reporting counts in parentheses. Token counts use completed attempts with "
                  "client-reported values. Providers account for caching and reasoning differently. "
                  "RSS samples cover the client process tree, including timeouts, excluding Ollama and grading. "
                  "Shared pages can count more than once. Missing measurements stay missing.", "",
                  "| Client | Model | Input tokens | Output tokens | Peak RSS MiB |",
                  "|---|---|---:|---:|---:|"])
    for agent, model in product(CLIENTS, MODELS):
        group = [r for r in rows if (r["agent"], r["model"]) == (agent, model)]
        completed = [r for r in group if r["exit"] == 0]
        lines.append(f"| {agent} | {model} | {metric(completed, 'input_tokens')} | "
                     f"{metric(completed, 'output_tokens')} | {metric(group, 'peak_rss_kib', 1024)} |")
    lines.extend(["", "## Paired completions", "",
                  "Both clients exited successfully on these pairs. Selection favors quicker tasks.", ""])
    def completed(agent):
        return {(r["model"], r["id"]): r for r in rows if r["agent"] == agent and r["exit"] == 0}
    cog = completed("cogbot")
    for agent in CLIENTS[1:]:
        other = completed(agent)
        keys = cog.keys() & other.keys()
        lines.append(f"- On {len(keys)} matched attempts Cogbot passed {passed(cog[k] for k in keys)} "
                     f"and {agent} passed {passed(other[k] for k in keys)}.")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--cogbot", type=int)
    parser.add_argument("--external", type=int)
    args = parser.parse_args()
    if args.source.is_dir():
        if not args.cogbot or not args.external:
            parser.error("Specify --cogbot and --external run IDs")
        rows = collect(args.source, {a: args.cogbot if a == "cogbot" else args.external for a in CLIENTS})
        Path("results-v0.13.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows), encoding="utf-8")
    else:
        rows = [json.loads(line) for line in args.source.read_text(encoding="utf-8").splitlines()]
    print(report(rows))
