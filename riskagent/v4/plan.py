"""Small typed query algebra. Both planners use the same executor and tools."""
from dataclasses import dataclass, asdict
from math import isfinite
from operator import lt, gt, le, ge
from statistics import median

from ..series import UNITS, aggregate, project, Unavailable


@dataclass(frozen=True)
class Window:
    model: str
    weeks: tuple[int, ...]
    field: str
    op: str
    sort: str = ""
    rank: int = 1
    where: tuple = ()

    def validate(self):
        if self.model not in ("lgbm", "scorecard") or self.field not in UNITS:
            raise Unavailable("Unknown series")
        if (not self.weeks or len(self.weeks) > 92 or len(set(self.weeks)) != len(self.weeks)
                or any(type(w) is not int or not 0 <= w <= 91 for w in self.weeks)):
            raise Unavailable("Invalid weeks")
        if self.op not in ("high", "low", "pool", "sum", "mean", "median", "range_ratio", "read",
                            "change", "relative", "observed_expected"):
            raise Unavailable("Unknown operation")
        if type(self.rank) is not int or self.rank < 1:
            raise Unavailable("Invalid rank")
        if self.op in ("high", "low"):
            if self.sort not in UNITS:
                raise Unavailable("Missing sort field")
        elif self.rank != 1 or self.sort or self.field == "week_num":
            raise Unavailable("Unexpected selection")
        if self.op == "pool" and self.field not in ("bad_rate", "mean_pd"):
            raise Unavailable("Incompatible weights")
        if self.op == "sum" and UNITS[self.field] != "count":
            raise Unavailable("Cannot add non-counts")
        if self.where:
            key, sign, value = self.where
            if (key not in UNITS or sign not in OPS or type(value) not in (int, float)
                    or not isfinite(value)):
                raise Unavailable("Invalid condition")


OPS = {"<": lt, ">": gt, "<=": le, ">=": ge}


def compute(query, plan):
    plan.validate()
    rows = [query.get("weekly", model=plan.model, week=w) for w in plan.weeks]
    if plan.where:
        key, sign, limit = plan.where
        rows = [r for r in rows if OPS[sign](project(query, r, key), limit)]
    if not rows:
        raise Unavailable("No qualifying week")
    field, op = plan.field, plan.op
    meta = asdict(plan)
    meta["eligible"] = len(rows)
    unit = UNITS[field]
    if op in ("high", "low"):
        keys = [project(query, r, plan.sort) for r in rows]
        if plan.rank > len(rows):
            raise Unavailable("Rank outside window")
        key = sorted(keys, reverse=op == "high")[plan.rank - 1]
        if keys.count(key) != 1 and field != plan.sort:
            raise Unavailable("Tied rank without a tie-break")
        record = rows[keys.index(key)]
        if keys.count(key) == 1:
            meta["selected_week"] = record["week_num"]
        value = project(query, record, field)
    elif op in ("pool", "sum", "mean"):
        value = aggregate(query, rows, field, op)
    elif op == "median":
        value = median(project(query, r, field) for r in rows)
    elif op == "range_ratio":
        values = [project(query, r, field) for r in rows]
        value = query.calc("div", max(values), min(values))
        unit = "number"
    elif op == "read" and len(rows) == 1:
        value = project(query, rows[0], field)
    elif op in ("change", "relative") and len(rows) == 2:
        base = project(query, rows[0], field)
        value = query.calc("sub", project(query, rows[1], field), base)
        if op == "relative":
            value = query.calc("div", value, base)
            unit = "ratio"
    elif op == "observed_expected" and field == "ae_ratio":
        observed = aggregate(query, rows, "bad_rate", "pool")
        expected = aggregate(query, rows, "mean_pd", "pool")
        value = query.calc("div", observed, expected)
    else:
        raise Unavailable("Incompatible window")
    return value, unit, meta
