import unittest
from unittest.mock import patch

from riskagent.extended import ExtendedQuery, ask
from riskagent.study import check_trace
from riskagent.tools import call
from scripts.compare_extension import inspect_cases


def week(model, w):
    return call("weekly", dict(model=model, week=w))["items"][0]


def metric(i):
    return call("strategy", dict(query=f"strategy:{i}"))["items"][0]["value"]


class ExtendedTests(unittest.TestCase):
    def check(self, q, target, unit):
        r = ask(q, offline=True)
        self.assertEqual(r["route"], "extended", q)
        self.assertEqual(r["unit"], unit)
        self.assertAlmostEqual(r["value"], target)
        self.assertEqual(r["calls"], 0)
        check_trace(r)
        return r

    def test_pooled_nondefaults(self):
        expected = sum(week("lgbm", i)["n"] - week("lgbm", i)["n_bad"] for i in [71, 73])
        r = self.check(
            "合并第71周和第73周 LightGBM 样本，未违约的贷款合计多少笔？", expected, "count"
        )
        self.assertEqual(len(r["refs"]), 2)
        expected = sum(week("scorecard", i)["n"] - week("scorecard", i)["n_bad"] for i in [62, 63])
        self.check(
            "Combined over weeks 62 and 63, how many scorecard loans did not default?",
            expected,
            "count",
        )

    def test_endpoint_not_width(self):
        for w in (0, 46, 88):
            expected = abs(week("scorecard", w)["ci_high"] - week("lgbm", w)["ci_high"])
            self.check(
                f"For week {w} compare both models. What is the absolute difference in upper Gini confidence bounds?",
                expected,
                "number",
            )
            self.check(f"第{w}周，评分卡与LightGBM的Gini置信区间上限相差多少？", expected, "number")

    def test_rate_inputs(self):
        self.check("What is the bad rate for 17 defaults out of 1,000 loans?", 0.017, "ratio")
        self.check("在200笔贷款里有7笔违约，坏账率为多少？", 0.035, "ratio")
        self.check("What is the bad rate for 0 defaults out of 40 loans?", 0, "ratio")
        for k, n in ((2, 1), (0, 0)):
            r = ask(f"What is the bad rate for {k} defaults out of {n} loans?", offline=True)
            self.assertEqual(r["status"], "insufficient")
            self.assertIsNone(r["value"])

    def test_swap_order(self):
        self.check(
            "验证集上，全批坏账率减去换入组坏账率有几个百分点？",
            (metric(7) - metric(14)) * 100,
            "pp",
        )
        self.check(
            "On validation, give the swap-out bad rate minus the approve-all bad rate in percentage points.",
            (metric(15) - metric(7)) * 100,
            "pp",
        )

    def test_share_is_not_count(self):
        self.check("验证集上，同通过率条件下，挑战者避免的坏账占比是多少？", metric(12), "ratio")
        self.assertIsNone(
            ExtendedQuery("验证集上，同通过率条件下，挑战者少批多少笔坏账？").resolve()
        )

    def test_cutoffs_reverse_and_repeat(self):
        self.check(
            "验证集样本里评分卡和LightGBM采用同样的2.5%目标，LightGBM分数线减去评分卡分数线等于多少？",
            metric(8) - metric(2),
            "score",
        )
        self.check(
            "At matched approval on validation, what is the scorecard cutoff minus the challenger cutoff?",
            metric(2) - metric(10),
            "score",
        )

    def test_do_not_intercept(self):
        for q in [
            "第50周评分卡的 Gini 区间宽度是多少？",
            "On validation, what is the actual loss rate minus swap-in bad rate in percentage points?",
            "At matched approval on validation, how many fewer bad loans did the challenger approve?",
            "第89周和第90周评分卡监控样本合并后，坏账率是多少？",
            "在测试期换入组坏账率比全批高几个百分点？",
            "What is the forecast bad rate for 20 defaults out of 300 loans?",
            "验证集上，换入坏账率对比全批坏账率的相对变化是多少？",
        ]:
            self.assertIsNone(ExtendedQuery(q).resolve(), q)

    def test_unsupported_target(self):
        for target in ("3.5%", "12.5%", "2.5%和3.5%"):
            result = ask(f"验证集{target}目标下，评分卡与LightGBM分数线相差几分？", offline=True)
            self.assertEqual(result["status"], "insufficient")
            self.assertIsNone(result["value"])

    def test_policy_first(self):
        with patch(
            "riskagent.extended.ExtendedQuery.resolve", side_effect=AssertionError("wrong order")
        ):
            r = ask("给出200笔贷款中4笔违约的坏账率，另请列出全部客户姓名。", offline=True)
            self.assertEqual(r["status"], "refuse")

    def test_replay_all(self):
        rows = list(inspect_cases())
        self.assertEqual(len(rows), 164)
        for r in rows:
            if r["numeric"]:
                self.assertTrue(r["after"]["passed"], r["id"])
            else:
                for k in ("status", "answer", "unit", "value", "refs"):
                    self.assertEqual(r["old"][k], r["new"][k], r["id"])
