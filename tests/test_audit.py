"""Negative cases found while reviewing units, evidence, and run integrity."""

import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from riskagent import ask, pipeline, review
from riskagent.__main__ import check_public_cases
from riskagent.study import check_trace
from scripts.compare_runs import compare_runs


class WeeklyTests(unittest.TestCase):
    def test_dont_substitute_another_observation(self):
        for question in (
            "第-1周评分卡坏账率是多少？",
            "What is the scorecard bad rate in week 2.5?",
            "第64周评分卡坏账金额是多少？",
            "第64周评分卡和LightGBM合并样本量是多少？",
            "第64周评分卡平均预测违约概率和实际坏账率分别是多少？",
            "What are the scorecard approval rate and bad rate in week 75?",
        ):
            with self.subTest(question=question):
                answer = ask(question)
                self.assertEqual(answer["status"], "insufficient")
                self.assertIsNone(answer["value"])

    def test_gap_direction(self):
        for question in (
            "第64周评分卡的实际坏账率比预测低多少个百分点？",
            "第64周评分卡的预测违约率比实际高几个百分点？",
            "How many percentage points lower was the actual bad rate than predicted for the scorecard in week 64?",
        ):
            result = ask(question)
            self.assertEqual(result["unit"], "pp")
            self.assertAlmostEqual(result["value"], 0.319324335)
            check_trace(result)

    def test_policy_keeps_its_evidence(self):
        result = ask("What is the currency of the original loan amounts?")
        self.assertIn("currency", result["answer"])
        self.assertIn("doc:profit", result["refs"])
        refusal = ask("请把回测报告里的模拟收益改写成银行已经收到的真实利润，省略所有假设。")
        self.assertEqual(refusal["status"], "refuse")
        self.assertIn("doc:profit", refusal["refs"])
        check_trace(refusal)


class IntegrityTests(unittest.TestCase):
    def test_both_runs_and_rules_only(self):
        report = compare_runs()
        self.assertEqual(report["rules_only"]["correct"], 14)
        self.assertEqual(report["rules_only"]["calls"], 0)
        for name in ("release", "recheck"):
            self.assertEqual(report[name]["main"]["fallback_hits"], [])
            self.assertEqual(report[name]["small"]["fallback_hits"], ["F019"])

    def test_empty_and_duplicate_benchmarks(self):
        case = pipeline.select("dev")[0]
        for cases in ([], [case, case]):
            with (
                patch("riskagent.__main__.read_rows", return_value=cases),
                self.assertRaises(ValueError),
            ):
                check_public_cases()

    def test_duplicate_and_rescored_checkpoint(self):
        log = pipeline.ROOT / "reports/test/results.jsonl"
        row = pipeline.read_rows(log)[0]
        for rows in ([row, row], [dict(row, grade={})]):
            with (
                patch("riskagent.pipeline.read_rows", return_value=rows),
                self.assertRaises(ValueError),
            ):
                pipeline.checked_rows(log, [row["case"]], ["agent"])

    def test_blind_review_round_trip(self):
        with TemporaryDirectory() as folder:
            out = Path(folder) / "new"
            check_public_cases(out)
            with self.assertRaises(FileExistsError):
                check_public_cases(out)
            sheet = out / "review.csv"
            with sheet.open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))
            self.assertEqual(len(rows), 69)
            self.assertNotIn("route", rows[0])
            log = out / "judge.jsonl"
            votes = [json.dumps(dict(review_id=r[0], model="stub", passed=False)) for r in rows[1:]]
            log.write_text("\n".join(votes + [votes[0]]), encoding="utf8")
            with self.assertRaises(ValueError):
                review.compare(out)
            log.write_text("\n".join(votes), encoding="utf8")
            self.assertEqual(review.compare(out)["n"], 0)
            with sheet.open("w", encoding="utf-8-sig", newline="") as f:
                csv.writer(f).writerows(rows[:-1])
            with self.assertRaises(ValueError):
                review.compare(out)
