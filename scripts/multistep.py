"""Paired replay on previously seen prompts and a separate multi-step test."""

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from riskagent import ask
from riskagent.grading import grade
from riskagent.pipeline import ROOT, read_rows
from riskagent.study import check_trace
from riskagent.v34 import ask as baseline

REPORT = ROOT / "reports/multistep"
SETS = {
    "original": ("cases", "holdout", "final"),
    "public": ("new_numeric", "new_qualitative"),
    "unseen": ("unseen",),
    "transfer": ("transfer",),
}


def compare(case):
    result = {"id": case["id"], "lang": case["lang"], "category": case["category"]}
    for key, answer in (("before", baseline), ("after", ask)):
        row = answer(case["question"])
        check_trace(row)
        verdict = grade(case, row)
        result[key] = dict(
            route=row["route"],
            value=row["value"],
            unit=row["unit"],
            passed=verdict["passed"],
            reason=verdict["reason"],
            refs=row["refs"],
        )
    return result


def summarize(records):
    # Use the reference rather than the predicted status to define the denominator.
    numeric = [r for r in records if r["numeric"]]

    def hits(key):
        return {r["id"] for r in numeric if r[key]["passed"] is True}

    before, after = hits("before"), hits("after")
    return dict(
        numeric=len(numeric),
        before=len(before),
        after=len(after),
        gains=sorted(after - before),
        losses=sorted(before - after),
    )


def replay():
    hashes = json.loads((REPORT / "frozen.json").read_text(encoding="utf8"))
    hashes.update(json.loads((REPORT / "transfer.json").read_text(encoding="utf8")))
    for name, digest in hashes.items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Frozen input changed: {name}")
    details, summary = [], {}
    for group, files in SETS.items():
        cases = [c for name in files for c in read_rows(ROOT / f"benchmark/{name}.jsonl")]
        records = [dict(compare(c), numeric=c["expected"]["value"] is not None) for c in cases]
        details.extend(records)
        summary[group] = summarize(records)
        if group in ("original", "public"):
            summary[group]["multistep"] = summarize(
                [r for r in records if r["category"] == "multistep"]
            )
    return summary, details


if __name__ == "__main__":
    summary, details = replay()
    if read_rows(REPORT / "comparison.jsonl") != details:
        raise SystemExit("Archived comparison differs from replay")
    print(json.dumps(summary, indent=2))
