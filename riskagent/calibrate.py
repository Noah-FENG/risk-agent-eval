"""Compare two model judges on the SAME anonymized candidates. Never substitute for humans."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor

from .agent import Chat, compact, record
from .grading import agreement, build_judge_messages, parse_judge
from .pipeline import read_rows
from .release import DEST
from .review import queue, read_votes

SCHEMA = record(passed={"type": "boolean"}, reason={"type": "string"})


def items():
    return {
        k: r
        for k, r in sorted(queue(DEST / "hybrid-main").items())
        if r["case"]["expected"]["value"] is None
    }


def vote(entry):
    key, row = entry
    model = Chat()
    content, usage = model.send(build_judge_messages(row["case"], row["result"]), SCHEMA)
    try:
        parsed = parse_judge(content)
    except ValueError:
        parsed = dict(passed=None, reason="invalid_format")
    return dict(review_id=key, model=model.model, usage=usage, **parsed)


def collect(name):
    path = DEST / f"judge-{name}.jsonl"
    done = read_rows(path) if path.exists() else []
    questions = list(items().items())
    if [r["review_id"] for r in done] != [k for k, _ in questions[: len(done)]]:
        raise ValueError("Changed answers")
    if any(r["model"] != Chat().model for r in done):
        raise ValueError("Model mismatch")
    with path.open("a", encoding="utf8") as f, ThreadPoolExecutor(2) as pool:
        for r in pool.map(vote, questions[len(done) :]):
            f.write(compact(r) + "\n")
            f.flush()


def audit():
    keys = items()
    main, small = (read_votes(DEST / f"judge-{m}.jsonl", keys) for m in ("main", "small"))
    pairs = [(main[k], small[k]) for k in keys if main[k] is not None and small[k] is not None]
    a = agreement(pairs)
    return {k: a[k] for k in ("n", "agreement", "kappa")} | dict(
        disagreements=a["fp"] + a["fn"], total=len(keys)
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["main", "small", "audit"])
    a = p.parse_args()
    if a.mode == "audit":
        print(json.dumps(audit(), indent=2))
    else:
        collect(a.mode)
