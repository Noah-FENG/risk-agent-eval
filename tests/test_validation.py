"""Independent checks of new reference values, paired replay and blind votes."""

import csv
import json
import re
import unicodedata
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from riskagent.pipeline import ROOT, read_rows
from scripts.generalization import load_cases, replay
from scripts.semantics import audit, review_items, validate_votes


def table(name):
    with (ROOT / "data" / f"{name}.csv").open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def targets():
    # Reference arithmetic uses raw tables only, independently of the query planner.
    weekly = {(r["model"], int(r["week_num"])): r for r in table("monitoring_weekly")}
    ae = {r[""]: r for r in table("monitoring_alerts") if r["rule"] == "A/E out of band"}
    strategy = [None] + [r["value"] for r in table("strategy_key_numbers")]

    def score(week, key):
        return float(weekly["scorecard", week][key])

    def tree(week, key):
        return float(weekly["lgbm", week][key])

    def gap(week):
        return tree(week, "mean_pd") - score(week, "mean_pd")

    start = int(float(ae["LightGBM"]["first_week"]))
    seen = int(float(ae["LightGBM"]["known_at_week, lag 13"]))
    return [
        score(37, "n_bad"),
        tree(76, "score_psi"),
        float(strategy[15]),
        float(ae["Scorecard"]["known_at_week, lag 39"]),
        score(75, "ci_high") - score(75, "ci_low"),
        tree(83, "n") - tree(83, "n_bad"),
        100 * (score(90, "mean_pd") - score(90, "bad_rate")),
        float(ae["LightGBM"]["known_at_week, lag 52"]) - 91,
        (score(70, "n_bad") + score(71, "n_bad")) / (score(70, "n") + score(71, "n")),
        1 - float(strategy[19]) / float(strategy[18]),
        100 * (tree(seen, "approval_at_cutoff") - tree(start, "approval_at_cutoff")),
        100 * (gap(87) - gap(66)),
    ]


class GeneralizationTests(unittest.TestCase):
    def test_unique_questions(self):
        cases = load_cases()
        for name in ("cases", "holdout", "final"):
            cases.extend(read_rows(ROOT / f"benchmark/{name}.jsonl"))
        normalized = {
            re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", r["question"]).casefold())
            for r in cases
        }
        self.assertEqual(len(normalized), 204)
        self.assertEqual(len({r["id"] for r in cases}), 204)

    def test_numeric_pairs(self):
        cases = load_cases()
        for i, target in enumerate(targets()):
            zh, en = cases[2 * i : 2 * i + 2]
            self.assertEqual((zh["lang"], en["lang"]), ("zh", "en"))
            self.assertEqual(zh["pair"], f"P{i + 1:02d}")
            self.assertEqual(zh["pair"], en["pair"])
            self.assertEqual(zh["expected"], en["expected"])
            self.assertAlmostEqual(zh["expected"]["value"], target, places=11)

    def test_new_qualitative_cases(self):
        questions = load_cases()[24:]
        cards = json.loads((ROOT / "data/cards.json").read_text(encoding="utf8"))
        self.assertEqual(len(questions), 16)
        for case in questions:
            self.assertIsNone(case["expected"]["value"])
            self.assertTrue(set(case["expected"]["refs"]) <= {c["ref"] for c in cards})

    def test_frozen_replay(self):
        result = replay()
        self.assertEqual(result["offline"]["both_languages"], 4)
        self.assertEqual(result["offline"]["strict_hits"], 12)
        self.assertEqual(result["main"]["strict_hits"], 4)
        self.assertEqual(result["small"]["strict_hits"], 2)
        for branch in ("main_hybrid", "small_hybrid"):
            self.assertEqual(result[branch]["strict_hits"], 12)


class SemanticTests(unittest.TestCase):
    def test_only_mutually_scored_items_count(self):
        # Synthetic votes never leave this temporary folder.
        items = review_items()
        rows = [dict(key=item["key"], passed=None, reason="") for item in items.values()]
        with TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a.json", Path(tmp) / "b.json"
            rows[-1]["passed"] = True
            a.write_text(json.dumps(rows), encoding="utf8")
            rows[-1]["passed"] = False
            rows[-2]["passed"] = True
            b.write_text(json.dumps(rows), encoding="utf8")
            human = audit([a, b])["human"]
            self.assertEqual(human["new"]["paired"], 1)
            self.assertEqual(human["new"]["agreement"], 0)
            self.assertEqual(human["new"]["disagreements"], [rows[-1]["key"]])
            self.assertIsNone(human["regression"]["agreement"])
            with self.assertRaises(ValueError):
                audit([a, a])

    def test_no_synthetic_human_labels(self):
        result = audit()
        self.assertIsNone(result["human"])
        self.assertEqual(result["ai"]["new"]["both_pass"], 7)
        self.assertEqual(len(result["ai"]["regression"]["disagreements"]), 2)

    def test_invalid_or_missing_votes(self):
        row = {"key": "a", "passed": None, "reason": ""}
        self.assertIsNone(validate_votes([row], {"a"})["a"])
        for rows in ([], [row, row], [dict(row, passed=1)], [dict(row, key="b")]):
            with self.assertRaises(ValueError):
                validate_votes(rows, {"a"})
