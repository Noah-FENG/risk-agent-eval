"""Replay V3.4 on new questions offline, or collect a fresh local model baseline."""

import argparse
import hashlib
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from riskagent.agent import Chat, compact
from riskagent.grading import grade
from riskagent.pipeline import ROOT, read_rows
from riskagent.study import check_trace
from riskagent.typed import typed_ask
from riskagent.v34 import ask

REPORT = ROOT / "reports/generalization"
MODELS = {"main": "qwen-local", "small": "qwen-small"}


def load_cases():
    for manifest in ("inputs", "frozen", "outputs"):
        hashes = json.loads((REPORT / f"{manifest}.json").read_text(encoding="utf8"))
        for name, digest in hashes.items():
            # The exact former package entry point moved when the live router changed.
            path = ROOT / ("riskagent/v34.py" if name == "riskagent/__init__.py" else name)
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError(f"Changed input or result: {name}")
    return read_rows(ROOT / "benchmark/new_numeric.jsonl") + read_rows(
        ROOT / "benchmark/new_qualitative.jsonl"
    )


def candidates(cases, branch):
    rows = read_rows(REPORT / f"{branch}.jsonl")
    results = []
    for case, row in zip(cases, rows, strict=True):
        if case["id"] != row["id"] or row.get("model") != MODELS.get(branch):
            raise ValueError(f"Wrong case or model in {branch}: {row['id']}")
        result = row["result"]
        if branch == "offline":
            actual = ask(case["question"])
            actual.pop("seconds")
            if actual != result:
                raise ValueError(f"Offline replay changed: {case['id']}")
        check_trace(result)
        results.append(result)
    return results


def summarize(cases, results):
    hits = Counter()
    languages = Counter()
    categories = Counter()
    numeric = status = ready = 0
    for case, result in zip(cases, results, strict=True):
        verdict = grade(case, result)
        if case["expected"]["value"] is None:
            status += verdict["checks"]["status"]
            ready += verdict["passed"] is None
            continue
        numeric += verdict["task_passed"]
        if verdict["passed"]:
            hits[case["pair"]] += 1
            languages[case["lang"]] += 1
            categories[case["category"]] += 1
    return {
        "numeric_hits": numeric,
        "strict_hits": sum(hits.values()),
        "both_languages": sum(n == 2 for n in hits.values()),
        "strict_by_language": {k: languages[k] for k in ("zh", "en")},
        "strict_by_category": {k: categories[k] for k in ("lookup", "calculation", "multistep")},
        "qualitative_status": status,
        "qualitative_structure": ready,
        "calls": sum(r["calls"] for r in results),
    }


def replay():
    cases = load_cases()
    offline = candidates(cases, "offline")
    report = {"offline": summarize(cases, offline)}
    for branch in MODELS:
        model = candidates(cases, branch)
        # The deployed fallback is exactly typed_ask(question, Chat()).
        combined = [
            b if a["route"] == "offline" else a for a, b in zip(offline, model, strict=True)
        ]
        report[branch] = summarize(cases, model)
        report[branch + "_hybrid"] = summarize(cases, combined)
    return report


def infer(case):
    client = Chat()
    return {"id": case["id"], "model": client.model, "result": typed_ask(case["question"], client)}


def collect(folder):
    client = Chat()
    if not client.local or client.model not in MODELS.values():
        raise ValueError("Use one of the two local model aliases in docs/RUNBOOK.md")
    cases = load_cases()
    folder.mkdir(parents=True, exist_ok=True)
    results = []
    with (
        (folder / f"{client.model}.jsonl").open("x", encoding="utf8", newline="\n") as stream,
        ThreadPoolExecutor(2) as pool,
    ):
        for row in pool.map(infer, cases):
            stream.write(compact(row) + "\n")
            stream.flush()
            results.append(row["result"])
    return summarize(cases, results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--collect", type=Path, help="Run the configured local model into a fresh file"
    )
    folder = parser.parse_args().collect
    print(json.dumps(collect(folder) if folder else replay(), indent=2))
