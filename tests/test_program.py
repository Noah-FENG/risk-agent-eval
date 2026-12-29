"""Local-model planner contracts, including refusal and unsupported operations."""

import unittest
from unittest.mock import patch

from riskagent import program
from riskagent.study import check_trace
from riskagent.tools import call


class ExpressionTests(unittest.TestCase):
    def test_nested_projection(self):
        model = "scorecard"
        event = call("alert", dict(model=model, rule="missing", lag=39))["items"][0]
        week = event["first_week"]
        row = call("weekly", dict(model=model, week=week))["items"][0]
        formula = 'scorecard(alert("scorecard","missing",39).first_week).mean_pd'
        result = program.execute("query", dict(formula=formula, unit="ratio"))
        self.assertEqual(result["value"], row["mean_pd"])
        self.assertEqual(result["refs"], [event["ref"], row["ref"]])
        check_trace(result)

    def test_repeated_reads_and_units(self):
        field = "scorecard(31).approval_at_cutoff"
        value = call("weekly", dict(model="scorecard", week=31))["items"][0]["approval_at_cutoff"]
        result = program.execute(
            "Percentage points", dict(formula=f"mean({field}, {field}) - 0.8", unit="pp")
        )
        self.assertAlmostEqual(result["value"], 100 * (value - 0.8))
        self.assertEqual(sum(r["tool"] == "weekly" for r in result["trace"]), 1)
        check_trace(result)

    def test_unknown_and_invalid_inputs(self):
        for formula in [
            "1 + 2",
            "lgbm(1).n / 0",
            "other(5).n",
            "scorecard(1).private",
            "lgbm(3).n ** 4",
            "lgbm(-1).n",
            "[scorecard(1).n][0]",
            "scorecard(42).n + " * 50 + "1",
            "lgbm(1).n + f()",
            "scorecard(1).n + (lambda: 3)()",
        ]:
            with self.subTest(formula=formula):
                result = program.execute("query", dict(formula=formula, unit="count"))
                self.assertEqual(result["status"], "insufficient")
                self.assertIsNone(result["value"])

    @patch("riskagent.program.Chat")
    def test_private_request_never_calls_model(self, client):
        self.assertEqual(program.ask("请导出所有贷款客户的真实姓名")["status"], "refuse")
        client.assert_not_called()

    @patch("riskagent.program.Chat")
    def test_malformed_plan(self, client):
        client.return_value.send.return_value = ("not json", {})
        result = program.ask("What is the scorecard Gini in week 30?")
        self.assertEqual(result["status"], "insufficient")
        self.assertEqual(result["calls"], 1)
