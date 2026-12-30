"""Separate V4 entry point, preserving V3.6 replay."""
import argparse
import json
from pathlib import Path

from . import ask
from ..agent import Chat


def main():
    cli = argparse.ArgumentParser(prog="python -m riskagent.v4")
    commands = cli.add_subparsers(dest="cmd", required=True)
    request = commands.add_parser("ask", help="offline by default")
    request.add_argument("question")
    request.add_argument("--local", choices=["base", "guided"], help="use a running local server")
    commands.add_parser("check", help="replay and verify committed artifacts offline")
    commands.add_parser("build", help="regenerate summary and page from stored predictions")
    capture = commands.add_parser("capture", help="100 calls to a local server, new file only")
    capture.add_argument("arm", choices=["base", "guided"])
    capture.add_argument("path", type=Path)
    predict = commands.add_parser("predict", help="record new offline answers without reference labels")
    predict.add_argument("questions", type=Path)
    predict.add_argument("output", type=Path)
    score = commands.add_parser("score", help="score saved new-batch predictions")
    score.add_argument("predictions", type=Path)
    score.add_argument("labels", type=Path)
    args = cli.parse_args()
    if args.cmd == "ask":
        result = ask(args.question, client=Chat() if args.local else None, guided=args.local == "guided")
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    elif args.cmd in ("predict", "score"):
        from . import challenge
        if args.cmd == "predict":
            challenge.predict(args.questions, args.output)
        else:
            print(json.dumps(challenge.score(args.predictions, args.labels), ensure_ascii=False, indent=2))
    elif args.cmd == "capture":
        from .probes import capture as record
        record(Chat(), args.path, guided=args.arm == "guided")
    else:
        from .replay import run
        run(build=args.cmd == "build")


if __name__ == "__main__":
    main()
