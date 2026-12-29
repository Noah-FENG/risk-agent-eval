"""Release acceptance tests. No network access or model weights required."""

import contextlib
import csv
import io
import json
import unittest
from unittest.mock import patch

from riskagent import calibrate
from riskagent import release as r
from riskagent.review import queue
from riskagent.study import paired, score, study


class ReleaseTests(unittest.TestCase):
    def test_entire_study_replays(self):
        with contextlib.redirect_stdout(io.StringIO()):
            r.freeze(r.DEST)
            for group in ["regression", "main", "small"]:
                r.compare(r.DEST, group, True)
            for group in ["regression", "holdout"]:
                study(r.BASE, group, True)

    def test_archived_candidates(self):
        from riskagent.experiment import saved

        rows = r.read_rows(r.BASE / "baseline-regression/results.jsonl")
        prior = saved()
        self.assertEqual(len(prior), 44)
        self.assertEqual(sum(row["origin"] == "archive" for row in rows), 44)
        for row in rows:
            if row["origin"] == "archive":
                self.assertEqual(row["result"], prior[row["case"]["id"]]["result"])

    def test_blind_queue(self):
        for folder in r.DEST.glob("hybrid-*"):
            with (folder / "review.csv").open(encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(stream)
                self.assertNotIn("route", reader.fieldnames)
                self.assertEqual(sorted(x["review_id"] for x in reader), sorted(queue(folder)))

    def test_judge_identity(self):
        self.assertEqual(calibrate.audit()["n"], 12)
        for branch, model in [("main", "qwen-local"), ("small", "qwen-small")]:
            path = r.DEST / f"judge-{branch}.jsonl"
            self.assertEqual({v["model"] for v in r.read_rows(path)}, {model})

    def test_offline_and_validation(self):
        with patch("riskagent.release.Chat", side_effect=AssertionError("network")):
            a = r.answer("第70周评分卡的平均预测违约率是多少？", offline=True)
            self.assertEqual(a["refs"], ["weekly:scorecard:70"])
            b = r.answer("What is the answer?", offline=True)
            self.assertEqual(b["status"], "insufficient")
            for bad in (" ", None, "x" * 513):
                with self.assertRaises(ValueError):
                    r.answer(bad)

    def test_no_mutation_of_cached_fallback(self):
        old = dict(route="general", answer="test")
        resp = r.answer("What is the answer?", fallback=lambda: old)
        self.assertEqual(resp["route"], "fallback")
        self.assertEqual(old["route"], "general")

    def test_pairing(self):
        rows = r.read_rows(r.DEST / "baseline-main/results.jsonl")
        other = r.read_rows(r.DEST / "hybrid-main/results.jsonl")
        with self.assertRaises(ValueError):
            paired(rows, other[::-1])
        diff = paired(rows, other)
        self.assertEqual(
            diff["gain"] - diff["loss"], score(other)["correct"] - score(rows)["correct"]
        )
        self.assertEqual(paired(rows, rows)["mcnemar_exact"], 1)
        self.assertEqual(sum(diff[k] for k in ("both", "neither", "gain", "loss")), 20)

    def test_standalone_dashboard(self):
        html = (r.DEST / "index.html").read_text(encoding="utf8")
        self.assertNotIn("/*DATA*/", html)
        data = json.loads(html.split("const data=", 1)[1].split(";\nconst $=", 1)[0])
        for group in ("main", "small"):
            for variant in ("baseline", "hybrid"):
                rows = r.read_rows(r.DEST / f"{variant}-{group}/results.jsonl")
                self.assertEqual(data[group][variant], rows)
        self.assertEqual(data["judges"], calibrate.audit())
