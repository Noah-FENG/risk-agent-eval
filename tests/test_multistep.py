"""Recalculate the two blind sets from source columns without the assistant's tools."""

import csv
import re
import unittest
from statistics import mean, median
from types import SimpleNamespace

from riskagent.pipeline import ROOT, read_rows
from scripts.multistep import REPORT, replay


def table(name):
    with (ROOT / "data" / f"{name}.csv").open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def series(model):
    return {
        int(r["week_num"]): SimpleNamespace(
            **{k: float(v) for k, v in r.items() if k not in ("model", "few_bads")}
        )
        for r in table("monitoring_weekly")
        if r["model"] == model
    }


def alert(model, rule, column="first_week"):
    rows = table("monitoring_alerts")
    return int(
        float(next(r[column] for r in rows if r[""] == model and r["rule"].startswith(rule)))
    )


def pooled(rows):
    return sum(r.n_bad for r in rows) / sum(r.n for r in rows)


def expected(rows):
    return sum(r.mean_pd * r.n for r in rows)


def plan_gap(a, b):
    return 100 * (
        (a.approval_at_cutoff - a.approval_shift) - (b.approval_at_cutoff - b.approval_shift)
    )


def targets():
    s, l = series("scorecard"), series("lgbm")
    sc, gb = "Scorecard", "LightGBM"
    first = alert(sc, "A/E")
    seen = alert(gb, "A/E", "known_at_week, lag 13")
    missing = alert(sc, "missing")
    window = [w for w in range(70, 74) if s[w].n_bad >= 100]
    psi = [l[w].score_psi for w in range(75, 78)]
    pair = s[first].n_bad + s[first - 1].n_bad
    drift = [l[w].score_psi for w in range(81, 84)]
    start = l[alert(gb, "A/E")]
    return {
        "unseen": [
            pooled([s[i] for i in range(47, 50)]),
            100 * (l[74].approval_at_cutoff - s[74].approval_at_cutoff),
            max([s[i] for i in range(65, 68)], key=lambda r: r.score_psi).z,
            sum(l[i].n - l[i].n_bad for i in (60, 61)),
            alert(sc, "feature") - missing,
            l[seen].score_psi,
            s[85].gini - s[84].gini - (l[85].gini - l[84].gini),
            mean(l[w].ae_ratio for w in range(31, 34)),
            min([w for w in window if w <= 72], key=lambda w: s[w].bad_rate),
            plan_gap(s[55], l[55]),
            pair,
            s[62].n / s[61].n - 1,
            l[78].ci_low - s[78].ci_high,
            s[88].n_bad / sum(s[w].n_bad for w in range(87, 90)),
            alert(gb, "A/E", "known_at_week, lag 39") - alert(sc, "A/E", "known_at_week, lag 26"),
            s[min(range(79, 82), key=lambda w: abs(l[w].ae_ratio - 1))].gini,
            expected([l[64], l[65]]) / (l[64].n + l[65].n),
            alert(gb, "approval", "weeks_flagged_before")
            - alert(gb, "A/E", "weeks_flagged_before"),
            max(psi) / min(psi),
            100 * (s[missing + 1].approval_at_cutoff - s[missing].approval_at_cutoff),
            max(range(22, 25), key=lambda w: l[w].ci_high - l[w].ci_low),
            l[73].n * (l[73].mean_pd - s[73].mean_pd),
            median(s[w].approval_shift for w in range(56, 59)),
            sum(l[w].n for w in range(81, 85) if l[w].score_psi > 0.06),
        ],
        "transfer": [
            sum(s[w].n - s[w].n_bad for w in (38, 39)),
            100 * (s[77].approval_at_cutoff - l[77].approval_at_cutoff),
            100 * (start.mean_pd - start.bad_rate),
            max([l[w] for w in range(60, 64)], key=lambda r: r.score_psi).approval_at_cutoff,
            alert(sc, "A/E", "known_at_week, lag 39") - missing,
            pooled([s[w] for w in range(86, 89)]),
            l[7].ci_low - s[7].ci_high,
            100
            * (
                (s[79].approval_at_cutoff - l[79].approval_at_cutoff)
                - (s[78].approval_at_cutoff - l[78].approval_at_cutoff)
            ),
            l[alert(sc, "feature")].score_psi,
            (l[74].n_bad + l[75].n_bad) / expected([l[74], l[75]]),
            s[85].n / s[84].n - 1,
            l[seen].approval_at_cutoff,
            max(window, key=lambda w: s[w].gini),
            alert(gb, "approval", "weeks_flagged_before")
            - alert(sc, "approval", "weeks_flagged_before"),
            abs(l[80].ae_ratio - 1) - abs(s[80].ae_ratio - 1),
            expected([l[w] for w in range(65, 68)]) / sum(l[w].n for w in range(65, 68)),
            round(s[90].n * (s[90].approval_at_cutoff - l[90].approval_at_cutoff)),
            max(drift) - min(drift),
            plan_gap(s[56], l[56]),
            pair,
        ],
    }


class TransferTests(unittest.TestCase):
    def test_all_reference_values(self):
        for name, values in targets().items():
            cases = read_rows(ROOT / f"benchmark/{name}.jsonl")
            for c, value in zip(cases, values, strict=True):
                self.assertAlmostEqual(c["expected"]["value"], value, places=10, msg=c["id"])

    def test_distinct_questions(self):
        rows = [r for path in (ROOT / "benchmark").glob("*.jsonl") for r in read_rows(path)]
        self.assertEqual(len(rows), 248)
        self.assertEqual(
            len({re.sub(r"\W+", "", r["question"].casefold()) for r in rows}), len(rows)
        )

    def test_paired_replay(self):
        summary, rows = replay()
        self.assertEqual(read_rows(REPORT / "comparison.jsonl"), rows)
        self.assertFalse(summary["original"]["losses"])
