"""Compare two local planning methods on the same inputs. Default to offline replay."""

import argparse
import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from riskagent import ask, program
from riskagent.agent import Chat, compact
from riskagent.grading import grade
from riskagent.pipeline import ROOT, read_rows
from riskagent.study import check_trace
from riskagent.typed import typed_ask
from riskagent.v34 import ask as baseline

REPORT = ROOT / "reports/multistep"


def cases():
    return read_rows(ROOT / "benchmark/transfer.jsonl") + read_rows(ROOT / "benchmark/unseen.jsonl")


def infer(case):
    q = case["question"]
    return dict(id=case["id"], program=program.ask(q), typed=typed_ask(q, Chat()))


def collect(out):
    client = Chat()
    if not client.local or client.model != "qwen-local":
        raise ValueError("Use the local 7B endpoint")
    out.parent.mkdir(exist_ok=True, parents=True)
    with out.open("x", encoding="utf8", newline="\n") as stream, ThreadPoolExecutor(2) as pool:
        for row in pool.map(infer, cases()):
            stream.write(compact(row) + "\n")
            stream.flush()
            print(row["id"], flush=True)


def replay(path):
    summary = {}
    for case, row in zip(cases(), read_rows(path), strict=True):
        if case["id"] != row["id"]:
            raise ValueError("Unpaired results")
        prompt = case["question"]
        saved = row["program"]
        if saved["route"] == "program":
            program_result = program.execute(prompt, saved["plan"])
            if any(saved[k] != v for k, v in program_result.items()):
                raise ValueError("Program replay mismatch")
        else:
            if saved["status"] != ask(prompt)["status"] or saved["calls"]:
                raise ValueError("Unexpected guard decision")
        results = dict(
            baseline=baseline(prompt), offline=ask(prompt), typed=row["typed"], program=saved
        )
        group = summary.setdefault(case["split"], {})
        for key, result in results.items():
            check_trace(result)
            verdict = grade(case, result)
            tally = group.setdefault(key, dict(n=0, hits=0, strict=0, abstained=0))
            tally["n"] += 1
            tally["hits"] += int(verdict["task_passed"] is True)
            tally["strict"] += int(verdict["passed"] is True)
            tally["abstained"] += int(result["status"] != "answer")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--collect", type=Path, help="Save two fresh 7B candidates per question to a new JSONL file"
    )
    out = parser.parse_args().collect
    if out:
        collect(out)
    else:
        for name, expected in json.loads(
            (REPORT / "transfer.json").read_text(encoding="utf8")
        ).items():
            if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != expected:
                raise ValueError(f"Frozen file changed: {name}")
    print(json.dumps(replay(out or REPORT / "programs.jsonl"), indent=2))
