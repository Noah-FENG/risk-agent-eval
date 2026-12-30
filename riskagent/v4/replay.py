"""Build or verify an offline review page. No model server is contacted here."""
from collections import Counter
import hashlib
import json
from pathlib import Path

from .. import ask as baseline
from ..pipeline import ROOT, read_rows
from ..study import check_trace
from . import ask
from .model import INSTRUCTIONS, GUIDE, SCHEMA
from .probes import pairs
from .quality import grade

OUT = ROOT / "reports/v4"
FILES = ("cases", "holdout", "final", "new_numeric", "new_qualitative", "unseen", "transfer")
ARMS = ("base", "guided")


def assess(case, result):
    check_trace(result)
    score = grade(case, result)
    row = {key: result[key] for key in ("status", "route", "answer", "unit", "value", "refs",
                                        "plan", "reason", "guard_reason") if key in result}
    row["failed"] = [name for name, ok in score["checks"].items() if ok is False]
    row["passed"] = score["passed"]
    row["trace"] = [[e["tool"], e["args"]] for e in result["trace"]]
    return row


def evaluate():
    from scripts.semantics import blind_item, review_items
    review = review_items()
    cases = [dict(case, source=name) for name in FILES
             for case in read_rows(ROOT / f"benchmark/{name}.jsonl")]
    probes = list(pairs())
    archives = {arm: list(read_rows(OUT / f"{arm}.jsonl")) for arm in ARMS}
    if any(len(x) != len(probes) for x in archives.values()):
        raise ValueError("Incomplete experiment")
    rows = []
    for i, case in enumerate(probes + cases):
        question = case["question"]
        row = dict(case)
        if i < len(probes):
            row["group"] = "paired"
            for arm, records in archives.items():
                record = records[i]
                if record["question"] != question or record["model"] != "qwen-local":
                    raise ValueError("Model replay mismatch")
                row[arm] = assess(case, ask(question, candidate=record["raw"]))
                row[arm]["proposal"] = record["raw"]
        elif case["expected"]["value"] is None:
            row["group"] = "review"
        elif case["source"] in ("unseen", "transfer"):
            row["group"] = "multi"
        else:
            row["group"] = "core"
        row["old"] = assess(case, baseline(question))
        result = ask(question)
        row["new"] = assess(case, result)
        if row["group"] == "review" and blind_item(case, result) != review[case["id"]]:
            raise ValueError("Qualitative answers changed. Rebuild the blind sheet before use.")
        rows.append(row)
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Duplicate case ID")
    return rows


def snapshot():
    """Normalized text hashes allow checkout on either Windows or Linux."""
    files = list((ROOT / "riskagent").rglob("*.py")) + list((ROOT / "data").glob("*.*"))
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(
        p.read_text(encoding="utf8").encode()).hexdigest()
        for p in sorted(files, key=lambda p: p.as_posix())}


def summary(rows):
    report = {}
    for group in ("multi", "core", "paired", "review"):
        part = [r for r in rows if r["group"] == group]
        metrics = report[group] = {"n": len(part)}
        for arm in ("old", "new") + (ARMS if group == "paired" else ()):
            passed = [r for r in part if r[arm]["passed"] is True]
            if group == "review":
                metrics[arm] = dict(structural_failures=sum(r[arm]["passed"] is False for r in part),
                                    pending=sum(r[arm]["passed"] is None for r in part))
                continue
            metrics[arm] = dict(passed=len(passed),
                                answered_failed=sum(r[arm]["passed"] is False and
                                                    r[arm]["status"] == "answer" for r in part),
                                no_answer=sum(r[arm]["status"] != "answer" for r in part))
            if group == "paired":
                counts = Counter(r["id"].split("-")[0] for r in passed)
                metrics[arm]["both"] = sum(n == 2 for n in counts.values())
                metrics[arm]["passed_zh"] = sum(r["lang"] == "zh" for r in passed)
                metrics[arm]["passed_en"] = sum(r["lang"] == "en" for r in passed)
        if group != "review":
            metrics["gains"] = [r["id"] for r in part if r["new"]["passed"] and not r["old"]["passed"]]
            metrics["losses"] = [r["id"] for r in part if r["old"]["passed"] and not r["new"]["passed"]]
    report["archive"] = {}
    for arm in ARMS:
        prompt = INSTRUCTIONS + (GUIDE if arm == "guided" else "")
        for key, body in (("request", json.dumps([prompt, SCHEMA], ensure_ascii=False, sort_keys=True)),
                          ("records", (OUT / f"{arm}.jsonl").read_text(encoding="utf8"))):
            report["archive"][f"{arm}_{key}_sha256"] = hashlib.sha256(body.encode()).hexdigest()
    report["snapshot"] = snapshot()
    return report


def run(build=False):
    rows = evaluate()
    report = summary(rows)
    payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    template = Path(__file__).with_name("dashboard.html").read_text(encoding="utf8")
    page = template.replace("__DATA__", payload.replace("<", r"\u003c"))
    files = {"summary.json": json.dumps(report, indent=2, ensure_ascii=False) + "\n",
             "index.html": page}
    for name, content in files.items():
        path = OUT / name
        if build:
            path.write_text(content, encoding="utf8", newline="\n")
        elif path.read_text(encoding="utf8") != content:
            raise SystemExit(f"Stale artifact: {name}. Inspect before running build.")
    for group, metrics in report.items():
        if group not in ("archive", "snapshot"):
            print(group, {k: v for k, v in metrics.items() if k not in ("gains", "losses")})
