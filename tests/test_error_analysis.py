from unittest import TestCase

from scripts.error_analysis import DEST, compare, load, markdown, outcomes, read_rows


class ErrorAnalysisTests(TestCase):
    def test_main(self):
        rows = load("main")
        self.assertEqual(len(rows), 20)
        self.assertEqual(outcomes(rows), (5, 14, 9, 0))
        self.assertEqual(outcomes([r for r in rows if r["lang"] == "zh"]), (2, 8, 6, 0))
        self.assertEqual(outcomes([r for r in rows if r["category"] == "multistep"]), (0, 2, 2, 0))

    def test_small(self):
        self.assertEqual(outcomes(load("small")), (5, 15, 10, 0))
        self.assertNotIn("F019", markdown("small"))
        self.assertIn("F019", markdown("main"))

    def test_pairs(self):
        rows = read_rows(DEST / "baseline-main/results.jsonl")
        other = read_rows(DEST / "hybrid-main/results.jsonl")
        self.assertEqual(outcomes(compare(rows, other[::-1])), (5, 14, 9, 0))
        for bad in (other[:-1], other + [other[0]]):
            with self.assertRaises(ValueError):
                compare(rows, bad)

    def test_detect_invalid_grade(self):
        rows = read_rows(DEST / "baseline-main/results.jsonl")
        other = read_rows(DEST / "hybrid-main/results.jsonl")
        other[0]["grade"]["task_passed"] = None
        with self.assertRaises(ValueError):
            compare(rows, other)
