"""Ask the assistant or run the original model evaluation suite."""

import argparse
import json
from pathlib import Path

from . import ask, review
from .agent import MODES, Chat, compact
from .agent import ask as model_ask
from .pipeline import ROOT, read_rows, run
from .report import render
from .typed import typed_ask


def check_public_cases(review_dir=None):
    """Run the current offline assistant. Keep semantic review separate from passes."""
    from .grading import grade
    from .study import check_trace

    passed, pending, failed = 0, [], []
    seen = set()
    for file in ("cases.jsonl", "holdout.jsonl", "final.jsonl"):
        cases = read_rows(ROOT / "benchmark" / file)
        if not cases:
            raise ValueError(f"Empty benchmark: {file}")
        for case in cases:
            if case["id"] in seen:
                raise ValueError(f"Duplicate case {case['id']}")
            seen.add(case["id"])
            answer = ask(case["question"])
            try:
                check_trace(answer)
            except ValueError as error:
                failed.append({"id": case["id"], "reason": str(error)})
                continue
            verdict = grade(case, answer)
            if verdict["passed"] is None:
                pending.append({"case": case, "result": answer, "grade": verdict})
            elif verdict["passed"]:
                passed += 1
            else:
                failed.append({"id": case["id"], "reason": verdict["reason"]})
    if review_dir is not None and pending:
        review_dir.mkdir(parents=True, exist_ok=False)
        with (review_dir / "results.jsonl").open("x", encoding="utf8") as stream:
            for row in pending:
                stream.write(compact(row) + "\n")
        review.export(review_dir)
    return {
        "total": len(seen),
        "numeric_passed": passed,
        "pending_review": len(pending),
        "failures": failed,
    }


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="python -m riskagent")
    sub = parser.add_subparsers(dest="cmd", required=True)
    check = sub.add_parser("check", help="Check all public cases offline")
    check.add_argument(
        "--review-dir", type=Path, help="Export pending results and blind CSV to a new directory"
    )

    single = sub.add_parser("ask", help="Ask a question offline by default")
    single.add_argument("question")
    options = single.add_mutually_exclusive_group()
    options.add_argument("--online", action="store_true", help="Allow model fallback")
    options.add_argument("--offline", action="store_true", help="Use local rules only (default)")
    options.add_argument("--mode", choices=MODES, help="Run a model baseline directly")
    single.add_argument("--typed", action="store_true", help="Run the typed model baseline")

    batch = sub.add_parser("eval", help="Run model baselines on the original benchmark")
    batch.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    batch.add_argument("--per-category", type=int)
    batch.add_argument("--workers", type=int, default=1)
    batch.add_argument("--modes", nargs="+", choices=MODES, default=MODES)
    batch.add_argument("--resume", action="store_true")
    batch.add_argument("--typed", action="store_true")
    batch.add_argument("--out", type=Path, required=True)

    for name, help_text in {
        "report": "Rebuild a baseline HTML report",
        "review": "Export a blind review sheet",
        "judge": "Request model judgments",
        "agreement": "Measure agreement with human reviews",
    }.items():
        sub.add_parser(name, help=help_text).add_argument("--out", type=Path, required=True)

    args = parser.parse_args(argv)
    if args.cmd == "ask" and args.typed:
        if args.mode not in (None, "agent") or args.offline or args.online:
            parser.error("--typed runs the agent baseline and cannot set fallback options")
    if args.cmd == "eval" and args.typed and "agent" not in args.modes:
        parser.error("--typed requires agent mode")
    return args


def execute(args):
    if args.cmd == "check":
        return check_public_cases(args.review_dir)
    if args.cmd == "ask":
        if not args.question.strip() or len(args.question) > 512:
            raise ValueError("Provide a 1-512 character question")
        if args.typed:
            return typed_ask(args.question, Chat())
        if args.mode:
            return model_ask(args.question, args.mode, Chat())
        return ask(args.question, offline=not args.online)

    out = args.out
    if args.cmd == "eval":
        run(out, args.split, args.per_category, args.workers, args.modes, args.resume, args.typed)
    if args.cmd in ("eval", "report"):
        stats = render(out)
        print(out / "index.html")
        return stats
    if args.cmd == "review":
        return {"blinded": review.export(out)}
    if args.cmd == "judge":
        review.judge(out)
        return {"saved": str(out / "judge.jsonl")}
    return review.compare(out)


def main(argv=None):
    try:
        result = execute(parse_args(argv))
    except (ValueError, OSError) as exc:
        raise SystemExit(f"{exc}  See README.md for setup.") from exc
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result.get("failures"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
