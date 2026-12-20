"""Reproduce the matched comparison. Run from any directory with Python 3.11+."""
from collections import Counter
import json
from pathlib import Path
from statistics import median

from report import AGENTS, CASES, MODELS, passed, tables, validate


def read(filename):
    path = Path(__file__).with_name(filename)
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def keyed(rows, agent):
    return {(r["model"], r["id"]): r for r in rows if r["agent"] == agent}


def check_runs(rows):
    # The jobs process groups of five consecutive tasks. Do not pool retries
    # or substitute the best task-level outcome from a different build.
    for agent in AGENTS:
        subset = [r for r in rows if r["agent"] == agent]
        if len({r["run"] for r in subset}) != 1:
            raise ValueError(f"Mixed workflow runs for {agent}")
        jobs = {}
        for row in subset:
            group = row["model"], row["id"] // 5
            if jobs.setdefault(group, row["job"]) != row["job"]:
                raise ValueError(f"Mixed jobs in {agent} {group}")
        if len(set(jobs.values())) != len(MODELS) * len(CASES) // 5:
            raise ValueError(f"Incomplete job matrix for {agent}")


def summarize(rows, baseline, initial):
    validate(rows)
    check_runs(rows)
    external = [r for r in rows if r["agent"] != "cogbot"]
    for previous in [baseline, initial]:
        if len(previous) != len(CASES) * len(MODELS):
            raise ValueError("Expected a complete Cogbot run")
        validate(previous + external)
        check_runs(previous + external)
    current = keyed(rows, "cogbot")
    old = keyed(baseline, "cogbot")
    print(*tables(rows), sep="\n\n")
    print()
    for label, trials in [("v0.11", baseline), ("v0.12 first", initial),
                          *((agent, list(keyed(rows, agent).values())) for agent in AGENTS)]:
        multi = [r for r in trials if CASES[r["id"]].public]
        timeouts = [r for r in trials if r["result"] == "timeout"]
        print(label, "passes", passed(trials), "two files", passed(multi),
              "median", round(median(r["seconds"] for r in trials), 2),
              "timeouts", len(timeouts), "edited at timeout", sum(bool(r["changed"]) for r in timeouts))
        if label == "cogbot":
            print("Two-file changes and outcomes", Counter((len(r["changed"]), r["result"]) for r in multi))
    for agent in ("claude", "codex"):
        other = keyed(rows, agent)
        completed = [k for k in current if "timeout" not in (current[k]["result"], other[k]["result"])]
        print("Both finished", len(completed), "cogbot", passed(current[k] for k in completed),
              agent, passed(other[k] for k in completed))
    for label, keep in (("Implementation", False), ("Two files", True)):
        keys = [k for k in current if bool(CASES[k[1]].public) == keep]
        won = [k for k in keys if current[k]["result"] == "pass" and old[k]["result"] != "pass"]
        lost = [k for k in keys if current[k]["result"] != "pass" and old[k]["result"] == "pass"]
        print(label, "previous", passed(old[k] for k in keys), "now", passed(current[k] for k in keys),
              "gained", len(won), "lost", len(lost), [(model, CASES[i].name) for model, i in lost])


if __name__ == "__main__":
    summarize(read("results-v0.12.jsonl"), read("results-v0.11-cogbot.jsonl"),
              read("results-v0.12-first.jsonl"))
