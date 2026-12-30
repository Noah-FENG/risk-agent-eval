import argparse
import json
from pathlib import Path
from . import ask


def main():
    cli = argparse.ArgumentParser(prog="python -m v41")
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("ask").add_argument("question")
    commands.add_parser("check", help="verify offline study")
    commands.add_parser("build", help="rebuild derived pages and summary only")
    reviews = commands.add_parser("merge", help="merge independent human review exports")
    for key in ("first", "second", "output"):
        reviews.add_argument(key, type=Path)
    reviews.add_argument("--third", type=Path)
    args = cli.parse_args()
    if args.command == "ask":
        print(json.dumps(ask(args.question), indent=2, ensure_ascii=False))
    elif args.command == "merge":
        from scripts.v41.review import run
        run(args.first, args.second, args.output, args.third)
    else:
        from scripts.v41.report import run
        run(build=args.command == "build")


if __name__ == "__main__":
    main()
