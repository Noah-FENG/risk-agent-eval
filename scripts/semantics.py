"""Verify the blind review sheet. Keep AI and human judgments separate."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from riskagent.grading import agreement, build_judge_messages
from riskagent.pipeline import ROOT, read_rows
from riskagent.v34 import ask
from scripts.generalization import candidates, load_cases

FOLDER = ROOT / "reports/semantic"


def blind_item(case, result):
    message = build_judge_messages(case, result)[1]
    item = json.loads(message["content"])
    payload = json.dumps(item, sort_keys=True, ensure_ascii=False).encode()
    key = hashlib.sha256(payload).hexdigest()[:16]
    return {"key": key, **item}


def review_items():
    """One anonymous row per qualitative question, including structural failures."""
    items = {}
    for name in ("cases", "holdout", "final"):
        for case in read_rows(ROOT / f"benchmark/{name}.jsonl"):
            if case["expected"]["value"] is None:
                items[case["id"]] = blind_item(case, ask(case["question"]))
    cases = load_cases()
    for case, result in zip(cases, candidates(cases, "offline"), strict=True):
        if case["expected"]["value"] is None:
            items[case["id"]] = blind_item(case, result)
    return items


def validate_votes(rows, keys):
    votes = {}
    for row in rows:
        key, passed = row["key"], row["passed"]
        if key in votes or key not in keys:
            raise ValueError("Duplicate or unknown candidate")
        if passed is not None and type(passed) is not bool:
            raise ValueError("Expected true, false or null")
        if not isinstance(row["reason"], str):
            raise ValueError("Invalid note")
        votes[key] = passed
    if set(votes) != keys:
        raise ValueError("Missing rows. Leave unscored verdicts null.")
    return votes


def summarize(items, votes):
    summary = {}
    for cohort, new in (("regression", False), ("new", True)):
        keys = [row["key"] for qid, row in items.items() if qid.startswith("S") == new]
        result = {"total": len(keys)}
        for name, labels in votes.items():
            result[name] = {
                "reviewed": sum(labels[k] is not None for k in keys),
                "passed": sum(labels[k] is True for k in keys),
            }
        if len(votes) == 2:
            a, b = votes.values()
            pairs = [(a[k], b[k]) for k in keys if a[k] is not None and b[k] is not None]
            stats = agreement(pairs)
            result.update(
                paired=stats["n"],
                both_pass=stats["tp"],
                both_fail=stats["tn"],
                agreement=stats["agreement"],
                kappa=stats["kappa"],
                disagreements=[
                    k for k in keys if a[k] is not None and b[k] is not None and a[k] != b[k]
                ],
            )
        summary[cohort] = result
    return summary


def audit(paths=()):
    items = review_items()
    keys = {item["key"] for item in items.values()}
    html = (FOLDER / "review.html").read_text(encoding="utf8")
    data = html.split('<script id="items" type="application/json">')[1].split("</script>")[0]
    if json.loads(data) != sorted(items.values(), key=lambda r: r["key"]):
        raise ValueError("Blind review candidates have changed")
    rows = read_rows(FOLDER / "ai.jsonl")
    ai = {}
    for name in ("A", "B"):
        ai[name] = validate_votes([dict(key=items[r["id"]]["key"], **r[name]) for r in rows], keys)
    people = {}
    if len(paths) > 2 or len({p.resolve() for p in paths}) != len(paths):
        raise ValueError("Use up to two distinct review files")
    for i, path in enumerate(paths, 1):
        people[f"reviewer_{i}"] = validate_votes(json.loads(path.read_text(encoding="utf8")), keys)
    return {"ai": summarize(items, ai), "human": summarize(items, people) if people else None}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "reviews", nargs="*", type=Path, help="JSON files exported by human reviewers"
    )
    print(json.dumps(audit(parser.parse_args().reviews), indent=2))
