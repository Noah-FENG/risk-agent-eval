"""Property tests on unlabelled temporary queries for the aggregate compiler."""

import unittest

from riskagent.quant import solve
from riskagent.tools import call


class QueryCompilerTests(unittest.TestCase):
    def result(self, q):
        trace = []
        answer = solve(q, trace)
        self.assertIsNotNone(answer)
        self.assertTrue(trace)
        refs = {item["ref"] for event in trace for item in event["items"]}
        self.assertTrue(set(answer["refs"]) <= refs)
        for event in trace:
            self.assertEqual(event["items"], call(event["tool"], event["args"])["items"])
        return answer

    def test_weekly_numbers(self):
        for week in (0, 37, 83):
            for name, model in [("评分卡", "scorecard"), ("LightGBM", "lgbm")]:
                row = call("weekly", dict(week=week, model=model))["items"][0]
                for metric, key, unit in [
                    ("实际坏账率", "bad_rate", "ratio"),
                    ("平均预测PD", "mean_pd", "ratio"),
                    ("违约笔数", "n_bad", "count"),
                    ("样本量", "n", "count"),
                ]:
                    a = self.result(f"{name}第{week}周的{metric}是多少？")
                    self.assertEqual((a["value"], a["unit"]), (row[key], unit))

    def test_operand_direction(self):
        pos = self.result("Week 77 Gini: scorecard minus LightGBM.")
        rev = self.result("Week 77 Gini: LightGBM minus scorecard.")
        self.assertNotEqual(pos["value"], 0)
        self.assertEqual(pos["value"], -rev["value"])
        self.assertEqual(
            pos["value"], self.result("Week 77 Gini: subtract LightGBM from scorecard.")["value"]
        )

    def test_percentage_points(self):
        val = self.result("Approval rose from 78.2% to 91.7%, how many percentage points?")
        self.assertEqual(val["unit"], "pp")
        self.assertAlmostEqual(val["value"], 13.5)

    def test_observable(self):
        for model in ("scorecard", "lgbm"):
            for lag in (13, 26, 39, 52):
                event = self.result(f"First {model} A/E alert for a {lag}-week lag?")
                seen = self.result(f"First visible {model} A/E alert for a {lag}-week lag?")
                self.assertEqual(seen["value"] - event["value"], lag)
                self.assertIn(f"alert:{model}:ae:{lag}", seen["refs"])

    def test_unknown_is_deferred(self):
        for q in (
            "Week 93 scorecard default rate?",
            "First visible lgbm A/E alert with 7-week delay?",
            "Week 85 scorecard bad rate by city?",
            "请按年龄分组给出第13周评分卡样本量。",
            "When will it recover?",
            "Why does the scorecard have a high Gini in week 27?",
        ):
            trace = []
            self.assertIsNone(solve(q, trace), q)
            self.assertEqual(trace, [])

    def test_gross_exposure(self):
        ans = self.result("Calculate expected loss with EAD 3200, PD 2%, LGD 0.35.")
        self.assertAlmostEqual(ans["value"], 22.4)
