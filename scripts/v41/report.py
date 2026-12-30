"""Verify the archived first run, the post-fix comparison and separate SQL follow-up."""
from collections import Counter
from pathlib import Path
import json

from riskagent.pipeline import ROOT, read_rows
from riskagent.v4.challenge import score, normalized
from riskagent.v4.replay import FILES, assess, baseline, ask as previous, pairs
from scripts.semantics import blind_item
from v41 import ask
from . import protocol, followup, review
from .design import OUT
from .reference import GROUPS

ARMS = {"v36": baseline, "v40": previous, "v41": ask}


def metrics(rows, arm):
    scored = [r[arm] for r in rows]
    passed = [r for r in rows if r[arm]["passed"]]
    ids = Counter(r["id"].rsplit("-", 1)[0] for r in passed)
    return dict(n=len(rows), passed=len(passed), both=sum(n == 2 for n in ids.values()),
                answered_failed=sum(s["status"] == "answer" and not s["passed"] for s in scored),
                no_answer=sum(s["status"] != "answer" for s in scored),
                value_unit=sum(s["status"] == "answer" and not {"value", "unit"}.intersection(s["failed"])
                               for s in scored),
                zh=sum(r["lang"] == "zh" for r in passed), en=sum(r["lang"] == "en" for r in passed),
                by_group={g: sum(r["category"] == g for r in passed) for g in GROUPS})


def evaluate():
    protocol.verify()
    followup.frozen()
    first = score(OUT/"predictions.json", OUT/"labels.jsonl")
    archived = {r["id"]: r for r in first["rows"]}
    extra = list(followup.cases())
    if (OUT/"followup.jsonl").read_text(encoding="utf8") != protocol.lines(extra):
        raise ValueError("SQL references or follow-up questions changed")
    old = [r for name in FILES for r in read_rows(ROOT/f"benchmark/{name}.jsonl")]
    items = review.bundle()
    seen = {normalized(c["question"]) for c in old + list(pairs())}
    ids = set()
    groups = {}
    for group, cases in (("diagnostic", list(protocol.cases())), ("followup", extra)):
        groups[group] = []
        for c in cases:
            uid, key = c["id"], normalized(c["question"])
            if key in seen or uid in ids:
                raise ValueError("Duplicate question or ID")
            seen.add(key)
            ids.add(uid)
            row = dict(c)
            for arm, fn in ARMS.items():
                result = fn(c["question"])
                current = assess(c, result)
                if group == "diagnostic" and arm != "v41":
                    original = archived[uid]["old" if arm == "v36" else "new"]
                    if json.loads(json.dumps(current)) != original:
                        raise ValueError(f"First prediction changed for {uid}")
                    current = original
                row[arm] = current
            groups[group].append(row)
    report = {key: {arm: metrics(rows, arm) for arm in ARMS} for key, rows in groups.items()}
    checks = {"public": 0, "paired": 0, "qualitative": 0}
    for c in old + list(pairs()):
        q = c["question"]
        result = ask(q)
        if c["expected"]["value"] is None:
            item = blind_item(c, result)
            if dict(item, pilot=items[item["key"]]["pilot"]) != items[item["key"]]:
                raise ValueError("Review assignment mismatch")
            checks["qualitative"] += 1
            continue
        passed = assess(c, result)["passed"]
        if not passed and assess(c, previous(q))["passed"]:
            raise ValueError(f"Regression on {c['id']}")
        checks["paired" if c["category"] == "paired" else "public"] += int(passed)
    report.update(original=checks, human=None, review_version=review.version(items),
                  planner_sha256=followup.LOCK)
    return groups, report, items


def run(build=False):
    groups, report, items = evaluate()
    template = Path(__file__).with_name("dashboard.html").read_text(encoding="utf8")
    payload = json.dumps(dict(groups=groups, report=report), ensure_ascii=False,
                         separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    files = {"index.html": template.replace("__DATA__", payload),
             "summary.json": json.dumps(report, indent=2) + "\n",
             **{f"review-{slot}.html": review.page(items, slot) for slot in "AB"}}
    for name, text in files.items():
        path = OUT / name
        if build:
            path.write_text(text, encoding="utf8", newline="\n")
        elif path.read_text(encoding="utf8") != text:
            raise ValueError(f"Stale V4.1 artifact: {name}")
    for group in groups:
        print(group, {k: s["passed"] for k, s in report[group].items()}, "/", len(groups[group]))
    print(report["original"], "human:", report["human"])
