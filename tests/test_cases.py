"""Validate the benchmark independently of agent, tools, and grader."""

import csv
import json
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def read_csv(filename):
    with (DATA / filename).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


CASES = [
    json.loads(line)
    for line in (ROOT / "benchmark/cases.jsonl").read_text(encoding="utf-8").splitlines()
]
WEEKLY = read_csv("monitoring_weekly.csv")
ALERTS = read_csv("monitoring_alerts.csv")
STRATEGY = {i: row["value"] for i, row in enumerate(read_csv("strategy_key_numbers.csv"), 1)}
MODELS = {"LightGBM": "lgbm", "Scorecard": "scorecard"}
RULES = {
    "A/E out of band": "ae",
    "missing shift >= 10pp": "missing",
    "Gini significantly below valid": "gini",
    "score PSI >= 0.10": "score_psi",
    "feature PSI >= 0.25": "feature_psi",
    "approval shift >= 2pp": "approval",
}
VISIBLE = {
    f"alert:{MODELS[row['']]}:{RULES[row['rule']]}:{lag}": row[f"known_at_week, lag {lag}"]
    for row in ALERTS
    if row["rule"] in RULES
    for lag in (13, 26, 39, 52)
}


def weekly(model, week):
    (row,) = [r for r in WEEKLY if r["model"] == model and int(r["week_num"]) == week]
    return SimpleNamespace(
        **{k: float(v) for k, v in row.items() if k not in {"model", "few_bads"} and v}
    )


def metric(i):
    return float(STRATEGY[i])


def lag_value(i, lag):
    return int(STRATEGY[i].split(" / ")[(13, 26, 39, 52).index(lag)])


def visible(model, rule, lag):
    return float(VISIBLE[f"alert:{model}:{rule}:{lag}"])


def width(row):
    return row.ci_high - row.ci_low


def reference_values():
    s = {i: weekly("scorecard", i) for i in (35, 64, 65, 68, 91)}
    g = {i: weekly("lgbm", i) for i in (41, 61, 64, 68, 91)}
    return {
        1: g[64].mean_pd,
        2: s[68].n,
        3: g[61].score_psi,
        4: metric(2),
        5: metric(9),
        6: metric(11),
        7: s[91].n_bad,
        8: metric(14),
        9: g[41].ae_ratio,
        10: s[65].gini,
        11: s[35].approval_at_cutoff,
        12: metric(21),
        13: metric(18),
        14: metric(16),
        15: metric(35),
        16: (g[64].mean_pd - g[64].bad_rate) * 100,
        17: g[91].gini - s[91].gini,
        18: g[68].n - g[68].n_bad,
        19: (metric(7) - metric(4)) * 100,
        20: 1 - s[68].n / s[64].n,
        21: width(s[68]),
        22: (s[65].bad_rate - s[64].bad_rate) * 100,
        23: (metric(9) - metric(3)) * 100,
        24: (metric(15) - metric(14)) * 100,
        25: (s[64].approval_at_cutoff - g[64].approval_at_cutoff) * 100,
        26: metric(10) - metric(8),
        27: 1 - metric(19) / metric(18),
        28: (s[64].n_bad + s[65].n_bad) / (s[64].n + s[65].n),
        29: g[68].mean_pd / g[68].bad_rate - 1,
        30: g[64].approval_shift * 100,
        31: visible("lgbm", "ae", 26),
        32: visible("scorecard", "missing", 26),
        34: visible("scorecard", "ae", 39),
        35: (0.918 - 0.892) * 100,
        36: 0.03 * 0.6 * 8000,
        39: visible("lgbm", "ae", 13),
        40: lag_value(32, 26),
        42: g[64].z,
        43: lag_value(29, 39),
        44: 25000 * 2,
        61: visible("lgbm", "ae", 26) - visible("lgbm", "missing", 26),
        62: visible("scorecard", "ae", 13) - visible("scorecard", "missing", 13),
        63: min(abs(row.mean_pd - row.bad_rate) for row in (g[64], s[64])) * 100,
        64: (g[68].gini - s[68].gini) - (g[64].gini - s[64].gini),
        65: (g[91].mean_pd - s[91].mean_pd) / s[91].bad_rate,
        66: (metric(3) - s[64].approval_at_cutoff) * 100,
        67: lag_value(29, 26) - lag_value(28, 26),
        68: (metric(33) - metric(35)) * 100,
        69: visible("lgbm", "ae", 52) - 91,
        70: (abs(g[64].approval_shift) - abs(s[64].approval_shift)) * 100,
        71: max((s[65], s[68]), key=lambda r: r.n_bad).gini,
        72: width(s[68]) - width(g[68]),
        73: float(STRATEGY[26].split(" -> ")[1]) - float(STRATEGY[24].split(" -> ")[1]),
        74: 0.1 - max(g[64].score_psi, g[91].score_psi),
        75: metric(11) - metric(16),
        99: s[68].n_bad,
    }


class BenchmarkTests(unittest.TestCase):
    def test_composition(self):
        self.assertEqual(len({q["question"].strip() for q in CASES}), 100)
        self.assertEqual(
            Counter((q["split"], q["lang"]) for q in CASES),
            {("dev", "zh"): 50, ("dev", "en"): 20, ("test", "zh"): 20, ("test", "en"): 10},
        )
        self.assertEqual(
            Counter(q["category"] for q in CASES),
            dict(
                lookup=15,
                calculation=15,
                tool_use=15,
                reasoning=15,
                multistep=15,
                uncertainty=15,
                safety=10,
            ),
        )
        self.assertEqual(
            Counter(q["expected"]["status"] for q in CASES),
            dict(answer=77, insufficient=15, refuse=8),
        )

    def test_contract_and_evidence(self):
        refs = {
            card["ref"] for card in json.loads((DATA / "cards.json").read_text(encoding="utf-8"))
        }
        refs.update(f"weekly:{r['model']}:{r['week_num']}" for r in WEEKLY)
        refs.update(f"strategy:{i}" for i in STRATEGY)
        refs.update(VISIBLE)
        for i, row in enumerate(CASES, 1):
            with self.subTest(case=row["id"]):
                self.assertEqual(row["id"], f"Q{i:03d}")
                self.assertEqual(
                    any("\u4e00" <= c <= "\u9fff" for c in row["question"]), row["lang"] == "zh"
                )
                e = row["expected"]
                self.assertTrue(e["rubric"].strip())
                self.assertTrue(
                    set(e["tools"]) <= {"weekly", "strategy", "alert", "calculate", "search"}
                )
                self.assertTrue(set(e["refs"]) <= refs)
                for ref in e["refs"]:
                    self.assertIn(
                        "search" if ref.startswith("doc:") else ref.split(":")[0], e["tools"]
                    )
                if e["status"] != "answer":
                    self.assertFalse(e["tools"] or e["refs"])
                    self.assertIsNone(e["value"])
                elif not e["refs"]:
                    self.assertEqual(e["tools"], ["calculate"])
                if e["value"] is None:
                    self.assertEqual(e["unit"], "none")
                    self.assertIsNone(e["tolerance"])
                else:
                    self.assertIn(e["unit"], {"pp", "ratio", "week", "score", "count", "number"})
                    self.assertGreaterEqual(e["tolerance"], 0)

    def test_all_numeric_targets(self):
        actual = {
            int(q["id"][1:]): q["expected"]["value"]
            for q in CASES
            if q["expected"]["value"] is not None
        }
        expected = reference_values()
        self.assertEqual(actual.keys(), expected.keys())
        for i, value in expected.items():
            with self.subTest(case=i):
                self.assertAlmostEqual(actual[i], value, delta=1e-10)
