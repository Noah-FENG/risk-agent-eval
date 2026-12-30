"""CSV-only reference calculations. This module does not import the assistant."""
import csv
from statistics import mean, median
from .design import ROOT, SPEC

GROUPS = ("basic", "composition", "stress")


def oracle():
    with (ROOT / "data/monitoring_weekly.csv").open(encoding="utf8", newline="") as f:
        table = {(r["model"], int(r["week_num"])): r for r in csv.DictReader(f)}
    for i, (model, a, b, task) in enumerate(SPEC, 1):
        rows = [table[model, w] for w in range(a, b+1)]
        yield reference(i, rows, task)


def reference(i, rows, task):
    def total(key, subset=rows):
        return sum(int(r[key]) for r in subset)

    def pool(subset):
        return total("n_bad", subset) / total("n", subset)

    def vals(key):
        return [float(r[key]) for r in rows]

    def pick(key, high, target="week_num", rank=1, subset=rows):
        ordered = sorted(subset, key=lambda r: float(r[key]), reverse=high)
        selected = ordered[rank - 1]
        if sum(float(r[key]) == float(selected[key]) for r in subset) != 1:
            raise ValueError("Non-unique projection")
        return float(selected[target])

    def unique_min(values):
        if values.count(min(values)) != 1:
            raise ValueError("Tie")
        return values.index(min(values))

    bad = vals("bad_rate")
    pd = vals("mean_pd")
    gini = vals("gini")
    approvals = vals("approval_at_cutoff")
    formulas = {
        1: ("ratio", lambda: pool(rows)),
        2: ("ratio", lambda: mean(bad)),
        3: ("count", lambda: total("n_bad")),
        4: ("number", lambda: median(gini)),
        5: ("ratio", lambda: sum(x*n for x, n in zip(pd, vals("n"))) / total("n")),
        6: ("week", lambda: pick("score_psi", True)),
        7: ("week", lambda: pick("approval_at_cutoff", False)),
        8: ("count", lambda: total("n") - total("n_bad")),
        9: ("week", lambda: pick("gini", True, subset=[r for r in rows if int(r["n_bad"]) >= 110])),
        10: ("week", lambda: pick("score_psi", False, subset=[r for r in rows if int(r["n_bad"]) < 90])),
        11: ("ratio", lambda: pick("gini", False, "approval_at_cutoff", 2)),
        12: ("ratio", lambda: pick("bad_rate", True, "mean_pd", 3)),
        13: ("number", lambda: pick("approval_at_cutoff", True, "gini")),
        14: ("count", lambda: pick("score_psi", True, "n")),
        15: ("ratio", lambda: pick("mean_pd", False, "bad_rate")),
        16: ("count", lambda: total("n", [r for r in rows if int(r["n_bad"]) > 200])),
        17: ("ratio", lambda: pool([r for r in rows if int(r["week_num"]) != pick("n", True)])),
        18: ("pp", lambda: (max(pd) - min(pd))*100),
        19: ("week", lambda: sum(x > y for x, y in zip(bad, pd))),
        20: ("week", lambda: vals("week_num")[unique_min([abs(x-1) for x in vals("ae_ratio")])]),
        21: ("ratio", lambda: total("n_bad", [r for r in rows if r["week_num"] == "72"]) / total("n_bad")),
        22: ("week", lambda: vals("week_num")[1 + unique_min([x-y for x, y in zip(approvals, approvals[1:])])]),
        23: ("number", lambda: mean(sorted(gini)[1:-1])),
        24: ("pp", lambda: (pool(rows) - mean(bad))*100),
    }
    unit, fn = formulas[i]
    integer = unit in ("count", "week")
    value = fn()
    if integer and int(value) != value:
        raise ValueError("Non-integral count")
    refs = [f"weekly:{r['model']}:{r['week_num']}" for r in rows]
    return dict(status="answer", value=int(value) if integer else value, unit=unit,
                tolerance=0 if integer else 1e-7, tools=["weekly"], refs=refs, rubric=task)
