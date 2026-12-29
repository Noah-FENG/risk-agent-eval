"""Check the delivered run bundle without launching a model or writing any output."""

import csv
import hashlib
import json
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from riskagent.agent import compact
from riskagent.grading import grade
from riskagent.pipeline import fingerprint, read_rows, select
from riskagent.report import summary
from riskagent.review import queue
from riskagent.tools import call


class Report(HTMLParser):
    def __init__(self):
        super().__init__()
        self.count = 0

    def handle_starttag(self, tag, attrs):
        if tag == "details":
            self.count += 1


def verify(out):
    config = json.loads((out / "config.json").read_text(encoding="utf-8"))
    cases = select(config["split"], config["per_category"])
    if out.name == "typed":
        digest = hashlib.sha256(compact(cases).encode())
        for path in (
            [ROOT / "riskagent" / f for f in ("agent.py", "tools.py", "grading.py")]
            + [out / "typed.py.txt"]
            + sorted((ROOT / "data").glob("*.*"))
        ):
            digest.update(path.read_bytes())
        expected = digest.hexdigest()
    else:
        expected = fingerprint(cases, config.get("typed", False))
    assert expected == config["fingerprint"], "Scoring, agent, data or question changes"
    expected_pairs = Counter((c["id"], m) for c in cases for m in config["modes"])
    rows = read_rows(out / "results.jsonl")
    assert Counter((r["case"]["id"], r["result"]["mode"]) for r in rows) == expected_pairs
    for row in rows:
        assert row["case"] in cases
        assert grade(row["case"], row["result"]) == row["grade"]
        for evt in row["result"]["trace"]:
            if not evt.get("error"):
                assert call(evt["tool"], evt["args"])["items"][:3] == evt["items"]
    assert summary(rows) == json.loads((out / "summary.json").read_text(encoding="utf-8"))
    html = Report()
    html.feed((out / "index.html").read_text(encoding="utf-8"))
    assert html.count == len(rows)
    with (out / "review.csv").open(encoding="utf-8-sig", newline="") as f:
        assert sorted(r["review_id"] for r in csv.DictReader(f)) == sorted(queue(out))
    print(out.name, len(rows), "records verified")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Do not use -O for verification")
    for run in ("pilot", "typed", "validated", "test"):
        verify(ROOT / "reports" / run)
