"""Shared dispatch. Calling ask without extra handlers reproduces V3.1."""

import argparse
import json
import time

from . import release
from .preflight import inspect_question


def ask(question: str, offline: bool = False, *, handlers=()) -> dict:
    """Each handler returns an answer or None. Only the winning trace is retained."""
    start = time.perf_counter()
    decision = inspect_question(question)
    if decision is not None:
        return decision

    for name, solve in handlers:
        trace = []
        result = solve(question, trace)
        if result is not None:
            return dict(
                result,
                route=name,
                mode="agent",
                trace=trace,
                guard_reason="numeric_extension" if name == "extended" else "explanation",
                calls=0,
                invalid=[],
                usage={"prompt_tokens": 0, "completion_tokens": 0},
                seconds=round(time.perf_counter() - start, 6),
            )

    result = release.answer(question, offline=offline)
    return dict(result, guard_reason="delegated_v3")


def run_legacy_cli(answer):
    """Shared by the V3.1 and V3.2 command lines."""
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--offline", action="store_true", help="Disable model fallback")
    args = parser.parse_args()
    try:
        result = answer(args.question, offline=args.offline)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    run_legacy_cli(ask)
