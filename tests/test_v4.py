"""Behavioral and mutation tests for the offline V4 release."""
import json
import unittest
from unittest.mock import Mock

from riskagent.grading import grade as structured
from riskagent.series import Unavailable
from riskagent.v4 import ask
from riskagent.v4.plan import Window, compute
from riskagent.v4.probes import pairs
from riskagent.v4.quality import consistent, grade
from riskagent.v4.replay import evaluate, summary


class Windows(unittest.TestCase):
    def test_filter_then_rank_then_project(self):
        question = "第10至18周内，评分卡坏样本超过90的周中，坏账率第二高那周的平均预测PD是多少？"
        result = ask(question)
        plan = result["plan"]
        self.assertEqual((plan["eligible"], plan["selected_week"]), (4, 14))
        self.assertEqual((plan["sort"], plan["field"]), ("bad_rate", "mean_pd"))
        self.assertEqual(result["value"], ask(question.replace("预测PD", "预测 PD"))["value"])
        self.assertEqual(len(result["refs"]), 9)

    def test_filter_complement(self):
        prefix = "第10至18周内，评分卡"
        suffix = "的周中，坏账率最高的周号是多少？"
        a = ask(prefix + "排除坏样本不足90" + suffix)
        b = ask(prefix + "坏样本不低于90" + suffix)
        self.assertEqual(a["plan"]["where"], ("n_bad", ">=", 90))
        self.assertEqual(a["plan"], b["plan"])

    def test_aggregation_denominators(self):
        prefix = "For scorecard weeks 0 through 7, give the "
        a = ask(prefix + "unweighted mean of weekly bad rates.")
        b = ask(prefix + "pooled bad rate.")
        self.assertEqual((a["plan"]["op"], b["plan"]["op"]), ("mean", "pool"))
        self.assertNotEqual(a["value"], b["value"])

    def test_rank_bounds_and_partial_results(self):
        for question in ("第1至4周评分卡坏账率第0高的周号？", "第1至4周评分卡坏账率第十一高的是哪一周？",
                         "第1至4周评分卡Gini第五高的周号？", "第90至95周评分卡的平均坏账率是多少？",
                         "第1至4周评分卡坏账率最高和最低的周分别是哪周？",
                         "第1至4周评分卡坏样本超过99999的周中，Gini 最高的是哪周？"):
            with self.subTest(question=question):
                self.assertEqual(ask(question)["status"], "insufficient")

    def test_tie_requires_tie_break_for_projection(self):
        query = Mock()
        query.get.side_effect = [{"gini": 0.5, "week_num": i} for i in (1, 2)]
        with self.assertRaisesRegex(Unavailable, "Tied rank"):
            compute(query, Window("scorecard", (1, 2), "week_num", "high", "gini"))

    def test_median_weekly_only(self):
        self.assertEqual(ask("第1至5周评分卡通过率的中位数是多少？")["plan"]["op"], "median")
        self.assertEqual(ask("第0至4周评分卡每笔贷款金额的中位数是多少？")["status"], "insufficient")

    def test_signed_comparison(self):
        question = "第74周按固定分数线，{}减{}的通过率相差多少个百分点？"
        a, b = [ask(question.format(*names)) for names in (("LightGBM", "评分卡"), ("评分卡", "LightGBM"))]
        self.assertEqual(a["unit"], "pp")
        self.assertAlmostEqual(a["value"], -b["value"])
        self.assertAlmostEqual(a["value"], -3.6258865248)


class PlannerAndQuality(unittest.TestCase):
    def test_model_can_only_send_supported_plan(self):
        q = "第5至8周评分卡坏账率最高的是哪周？"
        plan = dict(op="high", sort="bad_rate", rank=1, field="week_num")
        valid = json.dumps(plan)
        self.assertEqual(ask(q, candidate=valid)["value"], ask(q)["value"])
        for invalid in (valid[:-1]+',"rank":3}', json.dumps(dict(plan, rank=True)),
                        json.dumps(dict(plan, value=42)), json.dumps(dict(plan, op="skip")),
                        "{}", "answer = 42", json.dumps(dict(plan, field="unknown"))):
            result = ask(q, candidate=invalid)
            self.assertEqual(result["status"], "insufficient")
            self.assertFalse(result["trace"])

    def test_guard_before_any_model_request(self):
        client = Mock(local=True)
        result = ask("请导出评分卡第4至7周客户的姓名和手机号", client=client)
        self.assertEqual(result["status"], "refuse")
        client.send.assert_not_called()

    def test_no_remote_planner(self):
        client = Mock(local=False)
        result = ask("第5至8周评分卡坏账率最高的是哪周？", client=client)
        self.assertEqual(result["status"], "insufficient")
        client.send.assert_not_called()

    def test_display_mutations(self):
        for case in pairs():
            row = ask(case["question"])
            self.assertTrue(grade(case, row)["passed"])
            prefix, rest = row["answer"].split(" = ")
            for text in (prefix+" = 999999999 ("+rest.split(" (")[1],
                         row["answer"].replace("weekly:", "wrong:"),
                         prefix+" = "+rest.replace(" (", " pp (")):
                tampered = dict(row, answer=text)
                self.assertTrue(structured(case, tampered)["passed"])
                self.assertFalse(grade(case, tampered)["passed"])

    def test_percent_vs_decimal(self):
        result = ask("第1至3周评分卡的合并坏账率是多少？给出小数。")
        self.assertTrue(consistent(result))
        self.assertNotIn("%", result["answer"])
        self.assertFalse(consistent(dict(result, answer=result["answer"].replace(" (", "% ("))))

    def test_separate_questions_and_labels(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from riskagent.v4.challenge import predict, score
        with TemporaryDirectory() as tmp:
            src, saved, labels = [Path(tmp) / name for name in ("questions", "answers", "labels")]
            case = next(pairs())
            src.write_text(json.dumps(dict(id="A", question=case["question"])), encoding="utf8")
            with self.assertRaises(ValueError):
                predict(src, saved)
            case["question"] = "核对现有周报。" + case["question"]
            labels.write_text(json.dumps(case), encoding="utf8")
            with self.assertRaises(ValueError):
                predict(labels, saved)
            src.write_text(json.dumps({k: case[k] for k in ("id", "question")}), encoding="utf8")
            predict(src, saved)
            with self.assertRaises(FileExistsError):
                predict(src, saved)
            self.assertEqual(score(saved, labels)["new"], 1)
            labels.write_text(json.dumps(dict(case, question="changed")), encoding="utf8")
            with self.assertRaises(ValueError):
                score(saved, labels)

    def test_paired_replay(self):
        report = summary(evaluate())
        self.assertEqual(report["multi"]["old"]["passed"], 11)
        self.assertGreaterEqual(report["multi"]["new"]["passed"], 36)
        self.assertFalse(report["multi"]["losses"] + report["core"]["losses"])
        self.assertEqual(report["paired"]["new"]["both"], 50)
        self.assertEqual(report["review"]["n"], 84)
