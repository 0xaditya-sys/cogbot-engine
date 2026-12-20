"""Reproduce both comparisons and check that only Cogbot was rerun."""
from collections import Counter
import json
from pathlib import Path

from v013 import CASES, report

HERE = Path(__file__).resolve().parent


def load(suffix, cogbot_run):
    rows = [json.loads(line) for line in (HERE / f"results-v0.13{suffix}.jsonl").read_text(
        encoding="utf-8").splitlines()]
    generated = report(rows)
    if generated.strip() != (HERE / f"SCORECARD-v0.13{suffix}.md").read_text(encoding="utf-8").strip():
        raise ValueError("Recorded scorecard differs from the validated rows")
    shards = {}
    for row in rows:
        client = row["agent"]
        if row["run"] != (cogbot_run if client == "cogbot" else 50613695827):
            raise ValueError("Unexpected source run")
        key = client, row["model"], row["id"] // 10
        if shards.setdefault(key, row["artifact"]) != row["artifact"]:
            raise ValueError("Mixed trial shard")
    if len(set(shards.values())) != 80:
        raise ValueError("Expected 80 independent artifacts")
    return {(r["agent"], r["model"], r["id"]): r for r in rows}, generated


def compare():
    before, _ = load("-wrapper", 50633410830)
    final, scorecard = load("", 50614025433)
    if any(final[k] != before[k] for k in final if k[0] != "cogbot"):
        raise ValueError("External results changed between candidate runs")
    previous = [json.loads(line) for line in (HERE / "results-v0.12.jsonl").read_text(
        encoding="utf-8").splitlines()]
    baseline = {(r["agent"], r["model"], r["id"]): r for r in previous if r["agent"] == "cogbot"}
    if len(baseline) != 100 or any(k[2] >= 50 or final[k]["task"] != baseline[k]["task"] for k in baseline):
        raise ValueError("Unexpected v0.12 baseline")
    print(scorecard)
    print("## Cogbot changes across matched attempts\n")
    print("| Baseline | Scope | Before | Final | Gained | Lost |")
    print("|---|---|---:|---:|---:|---:|")
    for version, source in (("0.12", baseline), ("0.13 wrapper", before)):
        for title, two in (("All", False), ("Two files", True)):
            pairs = Counter((source[k]["result"] == "pass", final[k]["result"] == "pass")
                            for k in source if k[0] == "cogbot" and (not two or CASES[k[2]].public))
            n, kept = sum(pairs.values()), pairs[True, True]
            gained, lost = pairs[False, True], pairs[True, False]
            print(f"| {version} | {title} | {kept+lost}/{n} | {kept+gained}/{n} | {gained} | {lost} |")


if __name__ == "__main__":
    compare()
