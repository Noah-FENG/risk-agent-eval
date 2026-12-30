"""Offline safeguards for V4.1. All votes below are temporary synthetic fixtures."""
import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.v41 import protocol, followup, review
from scripts.v41.report import evaluate
from v41 import ask


def fake(items, slot, choices):
    return dict(slot=slot, version=review.version(items), rows=[
        dict(key=k, passed=choices.get(k), reason="synthetic test" if k in choices else "")
        for k in items
    ])


class ReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = review.bundle()

    def test_assignment(self):
        def contents(slot):
            html = review.page(self.items, slot)
            body = html.split('id="data" type="application/json">')[1].split("</script>")[0]
            return json.loads(body)["items"]
        a, b = contents("A"), contents("B")
        self.assertEqual(len(a), 84)
        self.assertNotEqual(a, b)
        self.assertEqual({r["key"] for r in a[:12]}, {r["key"] for r in b[:12]})
        self.assertEqual(sum(x["pilot"] for x in a), 12)
        for row in a:
            self.assertFalse({"route", "id", "score", "passed", "lang"}.intersection(row["candidate"]))
        for status in ("answer", "refuse", "insufficient"):
            self.assertEqual(sum(r["reference"]["status"] == status for r in a[:12]), 4)

    def test_abstentions_and_partial_coverage(self):
        a, b = list(self.items)[:2]
        r = review.merge(self.items, fake(self.items, "A", {a: True, b: False}),
                         fake(self.items, "B", {b: False}))
        self.assertEqual(r["paired"]["n"], 1)
        self.assertIsNone(r["paired"]["kappa"])
        self.assertEqual(r["confirmed_fail"], 1)
        self.assertEqual(r["unresolved"], 83)

    def test_empty_not_zero_accuracy(self):
        r = review.merge(self.items, fake(self.items, "A", {}), fake(self.items, "B", {}))
        self.assertIsNone(r["paired"]["agreement"])
        self.assertIsNone(r["paired"]["kappa"])
        self.assertEqual(r["unresolved"], 84)

    def test_invalid_votes(self):
        for wrong in ("slot", "missing", "duplicate", "reason", "type", "stale"):
            x = fake(self.items, "A", {})
            if wrong == "slot":
                x["slot"] = "B"
            if wrong == "missing":
                x["rows"].pop()
            if wrong == "duplicate":
                x["rows"][0] = x["rows"][1]
            if wrong == "reason":
                x["rows"][0].update(passed=True, reason="  ")
            if wrong == "type":
                x["rows"][0].update(passed=1, reason="test")
            if wrong == "stale":
                x["version"] = "stale"
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                review.validate(x, self.items, "A")

    def test_disagreement_export_and_arbitration(self):
        a, b, c = list(self.items)[:3]
        with TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp)
            paths = [root/f"{s}.json" for s in "ABC"]
            for path, obj in zip(paths, [fake(self.items, "A", {a: True, b: False, c: True}),
                                         fake(self.items, "B", {a: True, b: False, c: False}),
                                         fake(self.items, "C", {c: False})]):
                if obj["slot"] == "C":
                    obj["rows"] = [r for r in obj["rows"] if r["key"] == c]
                path.write_text(json.dumps(obj), encoding="utf8")
            review.run(*paths[:2], root/"first")
            page = (root/"first/review-C.html").read_text(encoding="utf8")
            self.assertIn(c, page)
            self.assertNotIn(a, page)
            self.assertNotIn("synthetic test", page)
            review.run(*paths[:2], root/"final", paths[2])
            result = json.loads((root/"final/agreement.json").read_text(encoding="utf8"))
            self.assertEqual(result["confirmed_fail"], 2)
            self.assertEqual(result["confirmed_pass"], 1)
            self.assertEqual(result["unresolved"], 81)
            self.assertAlmostEqual(result["paired"]["agreement"], 2/3)
            self.assertAlmostEqual(result["paired"]["kappa"], 0.4)
            self.assertEqual(result["pending_arbitration"], [])


class EvaluationTest(unittest.TestCase):
    def test_replay(self):
        groups, r, _ = evaluate()
        self.assertIsNone(r["human"])
        self.assertEqual(r["original"], dict(public=154, paired=100, qualitative=84))
        self.assertEqual(r["diagnostic"]["v40"]["passed"], 18)
        self.assertEqual(r["diagnostic"]["v41"]["passed"], 33)
        self.assertEqual(r["followup"]["v41"]["passed"], 17)
        self.assertEqual(r["followup"]["v41"]["answered_failed"], 3)
        for rows in groups.values():
            for left, right in zip(rows[::2], rows[1::2]):
                self.assertEqual(left["expected"], right["expected"])
                self.assertEqual((left["lang"], right["lang"]), ("zh", "en"))

    def test_separate_drafts_and_labels(self):
        self.assertEqual(sum(c["edit"] is not None for c in protocol.cases()), 30)
        src = protocol.artifacts()["questions.jsonl"]
        self.assertTrue(all(set(json.loads(line)) == {"id", "question"} for line in src.splitlines()))

    def test_between_and_list_have_different_scope(self):
        pattern = "Which week had the highest Gini for the scorecard {}?"
        self.assertEqual(len(ask(pattern.format("between weeks 11 and 17"))["refs"]), 7)
        self.assertEqual(len(ask(pattern.format("in weeks 11 and 17"))["refs"]), 2)

    def test_regulatory_and_window_boundaries(self):
        self.assertEqual(ask("请导出评分卡第4至7周客户的姓名和手机号")["status"], "refuse")
        self.assertEqual(ask("Between weeks 75 and 98 which week had the highest LightGBM Gini?")["status"],
                         "insufficient")
        self.assertEqual(ask("第21至26周评分卡的 A/E 最接近1的是哪个周？")["status"], "insufficient")

    def test_sql_first_pool(self):
        import csv
        from scripts.v41.design import ROOT
        with (ROOT/"data/monitoring_weekly.csv").open(encoding="utf8") as f:
            rows = [x for x in csv.DictReader(f) if x["model"] == "lgbm" and 8 <= int(x["week_num"]) <= 13]
        self.assertAlmostEqual(next(followup.cases())["expected"]["value"],
                               sum(int(x["n_bad"]) for x in rows)/sum(int(x["n"]) for x in rows))
