"""Export a blinded review queue. Neither judge nor reviewer alters the original record."""

import csv
import hashlib
import json

from .agent import Chat, compact
from .grading import agreement, build_judge_messages, parse_judge
from .pipeline import read_rows


def queue(out):
    rows = read_rows(out / "results.jsonl")
    mapped = {hashlib.sha256(compact(r).encode()).hexdigest()[:16]: r for r in rows}
    if len(mapped) != len(rows) or not rows:
        raise ValueError("Review queue is empty or contains duplicate records")
    return mapped


def safe_cell(s):
    return "'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s


def export(out):
    rows = queue(out)
    with (out / "review.csv").open("x", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["review_id", "question", "reference", "candidate", "human", "note"])
        for key in sorted(rows):
            row = rows[key]
            payload = json.loads(build_judge_messages(row["case"], row["result"])[1]["content"])
            w.writerow(
                [
                    key,
                    safe_cell(payload["question"]),
                    compact(payload["reference"]),
                    compact(payload["candidate"]),
                    "",
                    "",
                ]
            )
    return len(rows)


def judge(out):
    client = Chat()
    with (out / "judge.jsonl").open("x", encoding="utf-8") as f:
        for key, row in sorted(queue(out).items()):
            content, usage = client.send(build_judge_messages(row["case"], row["result"]))
            try:
                verdict = parse_judge(content)
            except ValueError:
                verdict = {"passed": None, "reason": "invalid_format"}
            f.write(compact(dict(review_id=key, model=client.model, usage=usage, **verdict)) + "\n")
            f.flush()


def read_votes(path, expected):
    """A blank verdict is allowed, a duplicate or missing candidate is not."""
    rows = read_rows(path)
    votes = {r["review_id"]: r["passed"] for r in rows}
    if len(rows) != len(votes) or set(votes) != set(expected):
        raise ValueError(f"Duplicate or missing judge IDs in {path}")
    if any(v is not None and type(v) is not bool for v in votes.values()):
        raise ValueError(f"Invalid judge verdict in {path}")
    if len({r["model"] for r in rows}) != 1:
        raise ValueError(f"Inconsistent judge models in {path}")
    return votes


def compare(out):
    keys = queue(out)
    votes = read_votes(out / "judge.jsonl", keys)
    pairs, seen = [], set()
    with (out / "review.csv").open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            key = row["review_id"]
            if key in seen or key not in votes:
                raise ValueError("Duplicate or unknown review_id")
            seen.add(key)
            label = row["human"].strip().lower()
            if label not in ("", "0", "1"):
                raise ValueError("human must be 1, 0 or blank")
            if label and votes[key] is not None:
                pairs.append((label == "1", votes[key]))
    if seen != set(keys):
        raise ValueError("Missing review rows. Leave unreviewed labels blank.")
    return dict(total=len(keys), **agreement(pairs))
