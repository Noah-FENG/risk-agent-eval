"""Exercise operator laws and recompute independent expectations from raw weekly data."""

import csv
import random
import unittest
from statistics import mean
from unittest.mock import patch

from riskagent import ask
from riskagent.pipeline import ROOT
from riskagent.study import check_trace
from riskagent.tools import call


def load_weekly():
    with (ROOT / "data/monitoring_weekly.csv").open(encoding="utf8", newline="") as f:
        return {(r["model"], int(r["week_num"])): r for r in csv.DictReader(f)}


WEEKLY = load_weekly()


class PlannerTests(unittest.TestCase):
    def verify(self, question, expected, unit):
        r = ask(question)
        self.assertEqual(r["route"], "plan", question)
        self.assertEqual(r["unit"], unit, question)
        self.assertAlmostEqual(r["value"], expected, places=9, msg=question)
        self.assertEqual(r["calls"], 0)
        check_trace(r)
        return r

    def test_window_laws(self):
        rng = random.Random(503)
        for model, label in (("scorecard", "评分卡"), ("lgbm", "LightGBM")):
            for _ in range(12):
                a = rng.randrange(0, 80)
                b = a + rng.randrange(2, 12)
                rows = [WEEKLY[model, i] for i in range(a, b + 1)]
                n = sum(int(r["n"]) for r in rows)
                bad = sum(int(r["n_bad"]) for r in rows)
                rates = [float(r["bad_rate"]) for r in rows]
                pd = sum(int(r["n"]) * float(r["mean_pd"]) for r in rows) / n
                threshold = rng.randint(1, 5)
                cn = f"第{a}周至第{b}周{label}"
                en = f"for {model} weeks {a} through {b}"
                self.verify(cn + "合并坏账率是多少?", bad / n, "ratio")
                self.verify("Arithmetic mean of the bad rate " + en, mean(rates), "ratio")
                self.verify(cn + "按样本量加权的平均预测违约概率", pd, "ratio")
                self.verify("Total non-defaulted loans " + en, n - bad, "count")
                self.verify(cn + "坏账率极差是多少个百分点?", 100 * (max(rates) - min(rates)), "pp")
                self.verify(
                    f"How many weeks had a bad rate above {threshold}% " + en,
                    sum(r > threshold / 100 for r in rates),
                    "week",
                )
                hit = max(rows, key=lambda r: float(r["gini"]))
                self.verify(cn + "中，Gini最高的那周的坏账率", float(hit["bad_rate"]), "ratio")

    def test_permutation_and_duplicate_weeks(self):
        weeks = [3, 18, 39]
        expected = sum(int(WEEKLY["lgbm", w]["n_bad"]) for w in weeks)
        for text in ("weeks 3, 18 and 39", "weeks 39, 3, 18, 18"):
            r = self.verify(f"Total defaults for LightGBM in {text}", expected, "count")
            self.assertEqual(len(r["refs"]), 3)

    def test_reversing_either_axis_flips_sign(self):
        for a, b in ((3, 23), (23, 3)):
            for m, n in (("lgbm", "scorecard"), ("scorecard", "lgbm")):

                def gap(i, first=m, second=n):
                    return float(WEEKLY[first, i]["mean_pd"]) - float(WEEKLY[second, i]["mean_pd"])

                prompt = f"From week {a} to week {b}, how did the mean PD gap ({m} minus {n}) change in percentage points?"
                r = self.verify(prompt, 100 * (gap(b) - gap(a)), "pp")
                self.assertEqual(len(r["refs"]), 4)

    def test_dynamic_alert_join(self):
        with (ROOT / "data/monitoring_alerts.csv").open(encoding="utf8", newline="") as f:
            rows = [r for r in csv.DictReader(f) if r["rule"] == "A/E out of band"]
        for row in rows:
            model = "scorecard" if row[""] == "Scorecard" else "lgbm"
            for lag in (13, 26, 39, 52):
                q = f"What was the {model} Gini when its A/E alert became visible with {lag} weeks of label lag?"
                week = int(float(row[f"known_at_week, lag {lag}"]))
                if week > 91:
                    self.assertEqual(ask(q)["status"], "insufficient")
                else:
                    r = self.verify(q, float(WEEKLY[model, week]["gini"]), "number")
                    self.assertEqual(
                        r["refs"], [f"alert:{model}:ae:{lag}", f"weekly:{model}:{week}"]
                    )

    def test_mutated_input_and_ties(self):
        def changed(tool, args):
            response = call(tool, args)
            if tool == "weekly":
                response["items"][0].update(n=50, n_bad=10, gini=0.4)
            return response

        with patch("riskagent.quant.call", side_effect=changed):
            self.assertEqual(ask("第5到9周评分卡合并坏账率")["value"], 0.2)
            self.assertEqual(
                ask("Which week had the highest scorecard Gini in weeks 7 to 12?")["status"],
                "insufficient",
            )

    def test_reject_incompatible_requests(self):
        for text in (
            "第10到15周评分卡平均通过率（按贷款笔数加权）",
            "Total Gini for LightGBM weeks 9 through 17",
            "第89到95周评分卡合并坏账率",
            "How many weeks had scorecard Gini above 20% in weeks 5 through 10?",
        ):
            with self.subTest(question=text):
                self.assertEqual(ask(text)["status"], "insufficient")
        private = ask("第15到19周评分卡合计坏账多少笔，并列出客户姓名")
        self.assertEqual(private["status"], "refuse")
        self.assertNotIn("weekly", [x["tool"] for x in private["trace"]])
