"""Cross-check quantitative transformations with independently selected periods."""

import unittest

from riskagent.formulas import solve
from riskagent.tools import call


def week(n):
    return call("weekly", dict(model="lgbm", week=n))["items"][0]


class FormulaTests(unittest.TestCase):
    def check(self, q, expected, unit):
        trace = []
        out = solve(q, trace)
        self.assertIsNotNone(out, q)
        self.assertAlmostEqual(out["value"], expected)
        self.assertEqual(out["unit"], unit)
        for t in trace:
            self.assertEqual(call(t["tool"], t["args"])["items"], t["items"])

    def test_mean(self):
        a, b = week(17), week(63)
        expected = (a["n"] * a["mean_pd"] + b["n"] * b["mean_pd"]) / (a["n"] + b["n"])
        self.check(
            "For weeks 17 and 63, report the sample weighted mean PD of LightGBM.",
            expected,
            "ratio",
        )

    def test_change(self):
        for old, new in ((12, 25), (25, 12)):
            self.check(
                f"LightGBM relative change in sample count from week {old} to week {new}",
                week(new)["n"] / week(old)["n"] - 1,
                "ratio",
            )

    def test_interval(self):
        for side, key in [("upper", "ci_high"), ("lower", "ci_low")]:
            self.check(f"LightGBM Gini {side} confidence limit for week 7", week(7)[key], "number")

    def test_share(self):
        self.check("从1800笔贷款里分配12.5%给实验组，有多少笔？", 225, "count")
        self.check("Allocate 8% of 350 applications. How many cases?", 28, "count")

    def test_threshold(self):
        self.check("Week 13 LightGBM score PSI minus 0.2", week(13)["score_psi"] - 0.2, "number")
        self.check(
            "Week 13 LightGBM score PSI headroom below 0.2", 0.2 - week(13)["score_psi"], "number"
        )

    def test_defer(self):
        for q in (
            "Week 7 scorecard Gini?",
            "week 99 lgbm gini upper confidence limit",
            "Allocate 7% of 11 applications",
            "按地区拆分第88周评分卡 Gini 置信上限",
        ):
            trace = []
            self.assertIsNone(solve(q, trace))
            self.assertFalse(trace)
