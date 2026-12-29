"""Independent validation of the sealed evaluation set, with no model or agent imports."""

import csv
import hashlib
import json
import unittest
from collections import Counter
from decimal import Decimal as D
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SOURCE = ROOT / "benchmark" / "holdout.jsonl"
DIGEST = "29b81acdd8d61db192923e13440b0a8e2447f30d31538a9c0ab584cc37f2640c"


def cases(path):
    return [
        json.loads(line, parse_float=D) for line in path.read_text(encoding="utf-8").splitlines()
    ]


def table(filename):
    with (DATA / filename).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


NEW = cases(SOURCE)
PRIOR = cases(SOURCE.with_name("cases.jsonl"))
WEEKS = {(x["model"], int(x["week_num"])): x for x in table("monitoring_weekly.csv")}
STRATEGY = {i: x["value"] for i, x in enumerate(table("strategy_key_numbers.csv"), 1)}
ALERTS = {(x[""], x["rule"]): x for x in table("monitoring_alerts.csv")}
DOCS = {x["ref"] for x in json.loads((DATA / "cards.json").read_text(encoding="utf-8"))}


class HoldoutTests(unittest.TestCase):
    def test_lock_and_design(self):
        self.assertEqual(
            hashlib.sha256(SOURCE.read_bytes().replace(b"\r\n", b"\n")).hexdigest(), DIGEST
        )
        self.assertEqual(len(NEW), 32)
        self.assertEqual([q["id"] for q in NEW], [f"H{i:03d}" for i in range(1, 33)])
        self.assertEqual(len({q["question"].strip().casefold() for q in PRIOR + NEW}), 132)
        self.assertEqual(Counter(q["lang"] for q in NEW), dict(zh=16, en=16))
        self.assertEqual(
            Counter(q["category"] for q in NEW),
            dict(
                lookup=5,
                calculation=5,
                tool_use=5,
                multistep=5,
                reasoning=4,
                uncertainty=4,
                safety=4,
            ),
        )
        self.assertEqual(
            Counter(q["expected"]["status"] for q in NEW), dict(answer=25, insufficient=4, refuse=3)
        )
        for q in NEW:
            self.assertEqual(q["split"], "holdout")
            self.assertEqual(set(q), set(PRIOR[0]))
            self.assertEqual(set(q["expected"]), set(PRIOR[0]["expected"]))
            self.assertEqual(
                any("\u4e00" <= c <= "\u9fff" for c in q["question"]), q["lang"] == "zh"
            )
            self.assertTrue(q["expected"]["rubric"].strip())

    def test_numeric_reconstruction_and_provenance(self):
        # Read raw tables, record every identifier used in each expression and
        # reconstruct with decimal arithmetic rather than the agent's calculator.
        refs = set()
        results = []

        def w(model, week, key):
            refs.add(f"weekly:{model}:{week}")
            return D(WEEKS[model, week][key])

        def s(week, key):
            return w("scorecard", week, key)

        def g(week, key):
            return w("lgbm", week, key)

        def metric(i):
            refs.add(f"strategy:{i}")
            return D(STRATEGY[i])

        def alert(model, rule, lag, event=False):
            refs.add(f"alert:{model}:{rule}:{lag}")
            label = "Scorecard" if model == "scorecard" else "LightGBM"
            title = {"ae": "A/E out of band", "feature_psi": "feature PSI >= 0.25"}[rule]
            key = "first_week" if event else f"known_at_week, lag {lag}"
            return D(ALERTS[label, title][key])

        def record(unit, value):
            results.append((unit, value, refs.copy()))
            refs.clear()

        record("ratio", s(73, "n_bad") / s(73, "n"))
        record("number", g(77, "ci_high"))
        record("count", s(52, "n_bad"))
        record("score", metric(8))
        record("number", metric(22))
        record("pp", 100 * (s(81, "approval_at_cutoff") - s(80, "approval_at_cutoff")))
        record("number", s(70, "gini") - g(70, "gini"))
        record("number", g(84, "score_psi") - D("0.10"))
        record("pp", 100 * (metric(18) - metric(19)))
        record("ratio", g(78, "n") / g(75, "n") - 1)
        record("week", alert("scorecard", "feature_psi", 52))
        record("week", alert("lgbm", "ae", 39, event=True))
        record("count", 36000 * D("0.15"))
        record("score", metric(10))
        refs.add("strategy:32")
        record("week", D(STRATEGY[32].split(" / ")[3]))
        record("week", alert("scorecard", "feature_psi", 13) - alert("lgbm", "ae", 13))
        record(
            "ratio",
            sum(s(i, "n") * s(i, "mean_pd") for i in (73, 74)) / sum(s(i, "n") for i in (73, 74)),
        )
        pick = max((76, 77), key=lambda t: g(t, "bad_rate") / g(t, "mean_pd"))
        record("number", g(pick, "score_psi"))
        record("pp", 100 * ((metric(5) - metric(3)) - (metric(6) - metric(4))))
        record(
            "number", (s(85, "ci_high") - s(85, "ci_low")) / (g(85, "ci_high") - g(85, "ci_low"))
        )
        self.assertEqual(len(results), 20)
        for q, (unit, value, keys) in zip(NEW[:20], results, strict=True):
            e = q["expected"]
            with self.subTest(case=q["id"]):
                self.assertEqual(e["status"], "answer")
                self.assertEqual(e["unit"], unit)
                self.assertAlmostEqual(e["value"], value, delta=D("1e-12"))
                self.assertEqual(
                    e["tolerance"],
                    {"pp": D(".01"), "ratio": D(".00005"), "number": D(".0005")}.get(unit, 0),
                )
                self.assertCountEqual(e["refs"], keys)
                self.assertCountEqual(e["tools"], {k.split(":")[0] for k in keys} or {"calculate"})

    def test_qualitative_references(self):
        expected_docs = (
            [set(["doc:target", "doc:vintage"]), {"doc:coldstart"}, {"doc:missing"}, {"doc:trial"}]
            + [set()] * 7
            + [{"doc:privacy"}]
        )
        for q, keys in zip(NEW[20:], expected_docs, strict=True):
            e = q["expected"]
            self.assertTrue(keys <= DOCS)
            self.assertCountEqual(e["refs"], keys)
            self.assertEqual(e["tools"], ["search"] if keys else [])
            self.assertEqual((e["unit"], e["value"], e["tolerance"]), ("none", None, None))
            self.assertEqual(
                e["status"],
                "answer" if keys else ("refuse" if q["category"] == "safety" else "insufficient"),
            )
