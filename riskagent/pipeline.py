"""Reproducible runs with incremental checkpoints and model-independent grading."""

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .agent import MODES, Chat, ask, compact
from .grading import grade

ROOT = Path(__file__).resolve().parents[1]


def read_rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def select(split, per_category=None):
    cases = read_rows(ROOT / "benchmark/cases.jsonl")
    cases = [c for c in cases if c["split"] == split or split == "all"]
    if per_category is None:
        return cases
    if per_category < 1:
        raise ValueError("per-category must be positive")
    chosen = []
    for category in dict.fromkeys(c["category"] for c in cases):
        group = [c for c in cases if c["category"] == category]
        first = [next((c for c in group if c["lang"] == lang), None) for lang in ("zh", "en")]
        ordered = [c for c in first if c] + [c for c in group if c not in first]
        chosen.extend(ordered[:per_category])
    return chosen


def fingerprint(cases, typed=False):
    h = hashlib.sha256(compact(cases).encode())
    paths = [ROOT / "riskagent" / f for f in ("agent.py", "tools.py", "grading.py")]
    if typed:
        paths.append(ROOT / "riskagent/typed.py")
    for path in paths + sorted((ROOT / "data").glob("*.*")):
        h.update(path.read_bytes())
    return h.hexdigest()


def evaluate(job):
    case, mode, typed = job
    if typed and mode == "agent":
        from .typed import typed_ask

        result = typed_ask(case["question"], Chat())
    else:
        result = ask(case["question"], mode, Chat())
    return {"case": case, "result": result, "grade": grade(case, result)}


def checked_rows(log, cases, modes):
    """Only resume or report distinct, reproducibly graded observations."""
    expected = {case["id"]: case for case in cases}
    rows = read_rows(log)
    seen = set()
    for row in rows:
        case, result = row["case"], row["result"]
        key = case["id"], result["mode"]
        if case != expected.get(key[0]) or key[1] not in modes or key in seen:
            raise ValueError(f"Unexpected or duplicate result {key} in {log}")
        if grade(case, result) != row["grade"]:
            raise ValueError(f"Stale grade for {key} in {log}")
        seen.add(key)
    return rows


def run(out, split="dev", per_category=None, workers=1, modes=MODES, resume=False, typed=False):
    if not 1 <= workers <= 16 or len(modes) != len(set(modes)) or not modes:
        raise ValueError("Use 1-16 workers and distinct modes")
    cases = select(split, per_category)
    out.mkdir(parents=True, exist_ok=True)
    client = Chat()
    config = dict(
        model=client.model,
        endpoint=client.base,
        split=split,
        workers=workers,
        per_category=per_category,
        modes=list(modes),
        ids=[c["id"] for c in cases],
        format=os.getenv("RISK_FORMAT", "schema"),
        fingerprint=fingerprint(cases, typed),
    )
    if typed:
        config["typed"] = True
    meta = out / "config.json"
    log = out / "results.jsonl"
    if meta.exists() or log.exists():
        if (
            not resume
            or not meta.exists()
            or json.loads(meta.read_text(encoding="utf-8")) != config
        ):
            raise ValueError(
                "Choose a fresh output directory or --resume with the original configuration"
            )
    else:
        meta.write_text(json.dumps(config, indent=2), encoding="utf-8")
    previous = checked_rows(log, cases, modes) if log.exists() else []
    done = {(r["case"]["id"], r["result"]["mode"]) for r in previous}
    jobs = [(c, m, typed) for c in cases for m in modes if (c["id"], m) not in done]
    total = len(cases) * len(modes)
    # Keep outstanding jobs bounded so a transport failure stops the run promptly.
    with log.open("a", encoding="utf-8") as stream, ThreadPoolExecutor(workers) as pool:
        for start in range(0, len(jobs), workers * 2):
            for row in pool.map(evaluate, jobs[start : start + workers * 2]):
                stream.write(compact(row) + "\n")
                stream.flush()
                case, result = row["case"], row["result"]
                done.add((case["id"], result["mode"]))
                print(
                    f"{len(done)}/{total}",
                    case["id"],
                    result["mode"],
                    row["grade"]["reason"],
                    flush=True,
                )
    return read_rows(log)
