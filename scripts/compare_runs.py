"""Verify both V3 runs and measure what model fallback adds to the frozen rules."""

import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from riskagent import release
from riskagent.grading import grade
from riskagent.pipeline import ROOT, read_rows
from riskagent.study import check_trace, score

MODELS = {"main": "qwen-local", "small": "qwen-small"}


def rules_only(cases):
    rows = []
    for case in cases:
        answer = release.answer(case["question"], offline=True)
        check_trace(answer)
        rows.append(dict(case=case, result=answer, grade=grade(case, answer)))
    return rows


def verified_rows(root, branch):
    """Require both model identity and a complete question-by-question replay."""
    config = root / f"baseline-{branch}" / "config.json"
    if json.loads(config.read_text(encoding="utf8"))["model"] != MODELS[branch]:
        raise ValueError(f"Unexpected model for {config}")
    with redirect_stdout(io.StringIO()):
        release.compare(root, branch, verify=True)
    return [
        read_rows(root / f"{kind}-{branch}" / "results.jsonl") for kind in ("baseline", "hybrid")
    ]


def describe(rows):
    stats = score(rows)
    return {
        key: stats[key]
        for key in ("numeric", "correct", "numeric_strict", "failed", "pending", "calls")
    }


def compare_runs():
    cases = read_rows(ROOT / "benchmark/final.jsonl")
    rules = rules_only(cases)
    results = {"rules_only": describe(rules)}
    for name in ("release", "recheck"):
        root = ROOT / "reports" / name
        release.freeze(root)
        results[name] = {}
        for branch in MODELS:
            baseline, hybrid = verified_rows(root, branch)
            fallback = [r for r in hybrid if r["result"]["route"] == "fallback"]
            results[name][branch] = {
                "baseline": describe(baseline),
                "hybrid": describe(hybrid),
                "fallback_count": len(fallback),
                "fallback_hits": [
                    r["case"]["id"] for r in fallback if r["grade"]["passed"] is True
                ],
            }
    return results


if __name__ == "__main__":
    print(json.dumps(compare_runs(), indent=2))
