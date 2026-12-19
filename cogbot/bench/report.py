"""Validate a complete comparison and render score tables from a JSONL file."""
import collections
import itertools
import json
from pathlib import Path
import statistics
import sys

from tickets import CASES

AGENTS = ("cogbot", "codex", "claude")
MODELS = ("qwen3.5:9b", "gemma4:e4b")
RESULTS = ("pass", "timeout", "unchanged", "failed", "scope", "invalid", "client_error")


def validate(rows):
    expected = set(itertools.product(MODELS, AGENTS, range(len(CASES))))
    for row in rows:
        key = row["model"], row["agent"], row["id"]
        if key not in expected:
            raise ValueError(f"Unexpected or duplicate trial {key}")
        expected.remove(key)
        case = CASES[row["id"]]
        if (row["task"], row["language"]) != (case.name, case.language) or row["result"] not in RESULTS:
            raise ValueError(f"Incorrect task metadata {key}")
        if (row["exit"] == "timeout") != (row["result"] == "timeout") and row["result"] not in ("scope","invalid"):
            raise ValueError(f"Inconsistent timeout {key}")
        if row["result"] == "pass" and (row["exit"] or not row["changed"]):
            raise ValueError(f"Inconsistent passing score {key}")
    if expected:
        raise ValueError(f"Missing {len(expected)} trials")


def passed(data):
    return sum(row["result"] == "pass" for row in data)


def tables(rows):
    validate(rows)
    languages = list(dict.fromkeys(case.language for case in CASES))
    header = ["Model", "Client", "Pass", "Timeout", "Unchanged", "Failed checks", "Other", "Median seconds"]
    detail = ["Model", "Client", *languages, "Two files"]
    summary = [header, ["---"]*len(header)]
    by_language = [detail, ["---"]*len(detail)]
    for model, agent in itertools.product(MODELS, AGENTS):
        selected = [row for row in rows if row["model"] == model and row["agent"] == agent]
        counts = collections.Counter(row["result"] for row in selected)
        summary.append([model, agent, counts["pass"], counts["timeout"], counts["unchanged"], counts["failed"],
                        sum(counts[k] for k in RESULTS[4:]), f"{statistics.median(r['seconds'] for r in selected):.1f}"])
        by_language.append([model, agent, *(passed(r for r in selected if r["language"] == lang) for lang in languages),
                           passed(r for r in selected if CASES[r["id"]].public)])
    for table in (summary, by_language):
        yield "\n".join("| " + " | ".join(map(str, line)) + " |" for line in table)


if __name__ == "__main__":
    print("\n\n".join(tables([json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines()])))
