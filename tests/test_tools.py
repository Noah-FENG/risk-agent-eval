"""Contract and data checks. All tests run with just the portable snapshot."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from riskagent.tools import DATA, LAGS, MODELS, RULES, SCHEMAS, call
from scripts.snapshot import snapshot


def items(name, **kwargs):
    result = call(name, kwargs)
    json.dumps(result, allow_nan=False)
    return result["items"]


class ToolTests(unittest.TestCase):
    def test_schemas(self):
        specs = {s["function"]["name"]: s["function"]["parameters"] for s in SCHEMAS}
        self.assertEqual(set(specs), {"weekly", "alert", "strategy", "search", "calculate"})
        self.assertEqual(set(specs["alert"]["required"]), {"model", "rule"})
        self.assertTrue(all(not spec["additionalProperties"] for spec in specs.values()))

    def test_weekly(self):
        for model in MODELS:
            rows = [items("weekly", model=model, week=w)[0] for w in range(92)]
            self.assertEqual(sum(r["n"] for r in rows[:64]), 256400)
            self.assertEqual(sum(r["n"] for r in rows[64:]), 244577)
            for week, row in enumerate(rows):
                self.assertEqual(row["ref"], f"weekly:{model}:{week}")
                self.assertAlmostEqual(row["n_bad"] / row["n"], row["bad_rate"])
                self.assertAlmostEqual(row["bad_rate"] / row["mean_pd"], row["ae_ratio"])
                self.assertIsInstance(row["few_bads"], bool)
        row = items("weekly", model="lgbm", week=64)[0]
        self.assertEqual((row["n"], row["n_bad"]), (10268, 322))
        self.assertAlmostEqual(row["approval_shift"], -0.049436587747888616)

    def test_alert_lags_and_no_trigger(self):
        for model in MODELS:
            for rule in RULES:
                default = items("alert", model=model, rule=rule)[0]
                self.assertEqual(default["ref"], f"alert:{model}:{rule}:26")
                for lag in LAGS:
                    row = items("alert", model=model, rule=rule, lag=lag)[0]
                    self.assertEqual(row["first_week"], default["first_week"])
                    event = row["first_week"]
                    expected = None if event is None else event + (lag if row["needs_label"] else 0)
                    self.assertEqual(row["known_at_week"], expected)
        self.assertIsNone(items("alert", model="lgbm", rule="score_psi")[0]["first_week"])
        self.assertEqual(items("alert", model="lgbm", rule="ae")[0]["known_at_week"], 91)
        self.assertEqual(
            items("alert", model="scorecard", rule="ae", lag=52)[0]["known_at_week"], 118
        )

    def test_strategy_and_cards(self):
        for i in range(1, 36):
            ref = f"strategy:{i}"
            (row,) = items("strategy", query=ref)
            self.assertEqual(row["ref"], ref)
            self.assertTrue(row["text"] and row["source"])
        self.assertEqual(items("strategy", query="strategy:11")[0]["value"], 884)
        self.assertEqual(items("strategy", query="strategy:32")[0]["value"], "27 / 40 / 53 / 66")
        self.assertEqual(items("strategy", query="strategy:36"), [])
        self.assertEqual(items("search", query="doc:unavailable"), [])
        self.assertEqual(items("search", query="xyzxyz"), [])
        data = json.loads((DATA / "cards.json").read_text(encoding="utf-8"))
        for card in data:
            self.assertTrue(card["source"] and card["text"])
            self.assertEqual(items("search", query=card["ref"]), [card])
        # A caller mutating a result must not affect subsequent answers.
        items("search", query="doc:lag")[0].clear()
        for name, query, ref in (
            ("search", "断供", "doc:missing"),
            ("search", "label lag", "doc:lag"),
            ("strategy", "评分卡 验证集 通过率", "strategy:3"),
            ("strategy", "revenue 25%", "strategy:35"),
        ):
            result = items(name, query=query)
            self.assertLessEqual(len(result), 4)
            self.assertEqual(result[0]["ref"], ref)

    def test_calculations(self):
        for op, expected in {"add": 5, "sub": 1, "mul": 6, "div": 1.5}.items():
            (row,) = items("calculate", op=op, a=3, b=2)
            self.assertEqual(row["value"], expected)
            self.assertTrue(row["ref"].startswith("calc:"))

    def test_invalid_inputs(self):
        for name, args in (
            ("exec", {}),
            ("weekly", []),
            ("weekly", {"model": "lgbm"}),
            ("weekly", {"model": "unknown", "week": 0}),
            ("weekly", {"model": "lgbm", "week": True}),
            ("weekly", {"model": "lgbm", "week": 92}),
            ("alert", {"model": "lgbm", "rule": "ae", "lag": 0}),
            ("alert", {"model": "lgbm", "rule": "new"}),
            ("search", {"query": " "}),
            ("search", {"query": "x" * 513}),
            ("strategy", {"query": "profits", "path": "../"}),
            ("calculate", {"op": "add", "a": float("nan"), "b": 1}),
            ("calculate", {"op": "mul", "a": 1e250, "b": 1e250}),
            ("calculate", {"op": "div", "a": 1, "b": 0}),
        ):
            with self.subTest(name=name, args=args), self.assertRaises(ValueError):
                call(name, args)

    def test_snapshot_round_trip(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp)
            snapshot(DATA, target, False)
            snapshot(DATA, target, True)
            self.assertEqual(len(list(target.iterdir())), 3)
            table = target / "monitoring_alerts.csv"
            table.write_text("unexpected,columns\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                snapshot(DATA, target, True)
            with self.assertRaises(ValueError):
                snapshot(target, target, False)


if __name__ == "__main__":
    unittest.main()
