"""Public commands for the V4.2 assistant and data operations report."""
import argparse
import json
from pathlib import Path
from . import ask


def main():
    cli = argparse.ArgumentParser(prog="python -m v42")
    sub = cli.add_subparsers(dest="cmd", required=True)
    query = sub.add_parser("ask")
    query.add_argument("question")
    query.add_argument("--as-of", type=int)
    query.add_argument("--lag", type=int)
    sub.add_parser("check", help="verify offline dashboard and review packs")
    sub.add_parser("build", help="rebuild public pages with no votes")
    collect = sub.add_parser("export", help="new private folder below runs/")
    collect.add_argument("folder", type=Path)
    collect.add_argument("reviews", nargs="*", type=Path)
    args = cli.parse_args()
    if args.cmd == "ask":
        print(json.dumps(ask(args.question, as_of=args.as_of, lag=args.lag), indent=2, ensure_ascii=False))
    else:
        from .operations import run
        run(args.cmd, getattr(args,"folder",None), getattr(args,"reviews",()))


if __name__ == "__main__":
    main()
