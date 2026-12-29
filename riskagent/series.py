"""Execute bounded plans over weekly observations. No language parsing or benchmark access."""

from dataclasses import dataclass
from functools import reduce
from operator import ge, gt, le, lt

from .quant import Query
from .typed import WEEK

UNITS = {**WEEK, "good": "count", "width": "number", "week_num": "week", "error": "ratio"}
COMPARATORS = {">": gt, "<": lt, ">=": ge, "<=": le}


@dataclass(frozen=True)
class Plan:
    models: tuple[str, ...]
    weeks: tuple[int, ...]
    metric: str
    operation: str
    selector: str | None = None
    # An alert can supply the first week, the observable week or both.
    event: tuple[str, int, tuple[str, ...]] | None = None
    pp: bool = False
    condition: tuple[str, float] | None = None


class Unavailable(ValueError):
    """The requested computation has no defensible single answer."""


def project(query, row, metric):
    if metric == "good":
        return query.calc("sub", row["n"], row["n_bad"])
    if metric == "width":
        return query.calc("sub", row["ci_high"], row["ci_low"])
    if metric == "error":
        return query.calc("sub", row["mean_pd"], row["bad_rate"])
    value = row[metric]
    if value is None:
        raise Unavailable("Missing observation")
    return value


def observations(query, plan):
    if plan.event:
        rule, lag, fields = plan.event
        event = query.get("alert", model=plan.models[0], rule=rule, lag=lag)
        weeks = tuple(event[key] for key in fields)
    else:
        weeks = plan.weeks
    if not weeks or any(w is None or not 0 <= w <= 91 for w in weeks):
        raise Unavailable("Outside the observed weeks or no alert")
    return [[query.get("weekly", model=m, week=w) for m in plan.models] for w in weeks]


def aggregate(query, rows, field, op):
    """Only performance fields share the denominator n. Never pool approval statistics."""

    def total(values):
        return reduce(lambda a, b: query.calc("add", a, b), values)

    if op == "pool":
        if field == "bad_rate":
            numerator = total(r["n_bad"] for r in rows)
        elif field == "mean_pd":
            numerator = total(query.calc("mul", r["mean_pd"], r["n"]) for r in rows)
        else:
            raise Unavailable("Incompatible weights")
        return query.calc("div", numerator, total(r["n"] for r in rows))

    values = [project(query, r, field) for r in rows]
    if op == "sum" and UNITS[field] == "count":
        return total(values)
    if op == "mean":
        return query.calc("div", total(values), len(values))
    raise Unavailable("Cannot add non-counts")


def evaluate(query, plan):
    grid = observations(query, plan)
    field, op = plan.metric, plan.operation
    rows = [row for group in grid for row in group]
    unit = UNITS[field]
    if plan.condition:
        symbol, limit = plan.condition
        compare = COMPARATORS[symbol]
        return sum(compare(project(query, r, field), limit) for r in rows), "week"
    if op in ("mean", "sum", "pool"):
        if len(plan.models) != 1:
            raise Unavailable("Cannot combine overlapping model populations")
        return aggregate(query, rows, field, op), unit

    if op in ("max", "min"):
        key = plan.selector or field
        values = [project(query, r, key) for r in rows]
        best = (max if op == "max" else min)(values)
        if key != field and values.count(best) != 1:
            raise Unavailable("No unique extremum")
        return project(query, rows[values.index(best)], field), unit

    # Reduce the model axis before the time axis: gap(t) = A(t) minus B(t).
    if len(grid) > 1 and len(plan.models) == 2:
        values = [
            query.calc("sub", project(query, a, field), project(query, b, field)) for a, b in grid
        ]
    else:
        values = [project(query, r, field) for r in rows]
    if op == "read" and len(values) == 1:
        return values[0], unit
    if op == "spread" and len(values) > 1:
        return query.calc("sub", max(values), min(values)), unit
    if len(values) != 2:
        raise Unavailable("Two operands required")
    a, b = values
    if op == "divide":
        return query.calc("div", a, b), "number"
    if op in ("relative", "decline"):
        delta = query.calc("sub", b, a) if op == "relative" else query.calc("sub", a, b)
        return query.calc("div", delta, a), "ratio"
    if op == "change":
        return query.calc("sub", b, a), unit
    if op == "subtract":
        return query.calc("sub", a, b), unit
    raise Unavailable("Unknown operation")


def execute(plan: Plan, query: Query):
    value, unit = evaluate(query, plan)
    if plan.pp:
        if unit != "ratio" or (
            plan.operation not in {"change", "subtract", "spread"} and plan.metric != "error"
        ):
            raise Unavailable("Percentage points require a difference of rates")
        value, unit = query.calc("mul", value, 100), "pp"
    return value, unit
