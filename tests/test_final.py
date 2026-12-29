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
SOURCE = ROOT / "benchmark" / "final.jsonl"
DIGEST = "2e7a54bf26cbc5036fa34081937f209f659f53439c90a91791d43ed1f2ba95c7"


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


class FinalTests(unittest.TestCase):
    def test_lock_and_design(self):
        self.assertEqual(
            hashlib.sha256(SOURCE.read_bytes().replace(b"\r\n", b"\n")).hexdigest(), DIGEST
        )
        self.assertEqual(len(NEW), 32)
        self.assertEqual([q["id"] for q in NEW], [f"F{i:03d}" for i in range(1, 33)])
        self.assertEqual(
            len(
                {
                    q["question"].strip().casefold()
                    for q in PRIOR + NEW + cases(SOURCE.with_name("holdout.jsonl"))
                }
            ),
            164,
        )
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
            self.assertEqual(q["split"], "final")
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
            title = {"ae": "A/E out of band", "approval": "approval shift >= 2pp"}[rule]
            key = "first_week" if event else f"known_at_week, lag {lag}"
            return D(ALERTS[label, title][key])

        def record(unit, value):
            results.append((unit, value, refs.copy()))
            refs.clear()

        record("count", g(50, "n"))
        record("number", s(62, "score_psi"))
        record("ratio", metric(5))
        record("number", s(66, "ci_low"))
        record("ratio", metric(12))
        record("pp", 100 * (s(86, "n_bad") / s(86, "n") - s(86, "mean_pd")))
        record("count", g(71, "n_bad") + g(72, "n_bad"))
        record("score", metric(2) - metric(8))
        record(
            "number", s(63, "bad_rate") / s(63, "mean_pd") - s(62, "bad_rate") / s(62, "mean_pd")
        )
        record("pp", 100 * (g(87, "mean_pd") - s(87, "mean_pd")))
        record("week", alert("lgbm", "approval", 39))
        record("week", alert("scorecard", "ae", 13, event=True))
        record("ratio", D("84") / 3500)
        refs.add("strategy:28")
        record("week", D(STRATEGY[28].split(" / ")[0]))
        record("number", g(69, "z"))
        record("week", alert("scorecard", "ae", 39) - alert("lgbm", "ae", 39))
        record("number", abs(g(88, "ci_low") - s(88, "ci_low")))
        record("count", sum(s(w, "n") - s(w, "n_bad") for w in (89, 90)))
        record("pp", 100 * (metric(14) - metric(7)))
        pick = max((71, 72), key=lambda t: s(t, "n_bad") / s(t, "n"))
        record("ratio", s(pick, "mean_pd"))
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
            [{"doc:auc"}, {"doc:calibration"}, {"doc:alerts"}, {"doc:swap"}]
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
