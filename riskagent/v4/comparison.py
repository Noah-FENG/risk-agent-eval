"""Signed comparisons of same-week, same-population model measurements."""
import re

from ..quant import MODELS, QUALITATIVE, PP
from ..series import Unavailable, project


def operands(q):
    """Use the operands around the subtraction, not model order in the preamble."""
    names = sorted((m.start(), model) for model, expr in MODELS.items()
                   for m in re.finditer(expr, q.q))
    for sign in re.finditer(r"减去?|minus|比|than|subtract", q.q):
        before = [model for pos, model in names if pos < sign.start()]
        after = [model for pos, model in names if pos > sign.end()-1]
        if before and after and before[-1] != after[0]:
            return before[-1], after[0]
    raise Unavailable("Specify subtraction order")


def comparison(q):
    if (len(q.models) != 2 or len(q.weeks) != 1 or q.delays or
            q.has(QUALITATIVE + r"|告警|alert|weeks?\s*\d+ *(-|through|to)|第\d+周?[至到-]")):
        return None
    unit = "number"
    if q.has("gini|基尼") and q.has("下限|lower end") and q.has("上限|upper end"):
        field = "interval_gap"
        if q.has("above the upper end.*lower end"):
            left, right = reversed(q.models)
        elif q.has("下限.*减.*上限|lower end.*minus.*upper end"):
            left, right = operands(q)
        else:
            raise Unavailable("Specify interval endpoints")
    else:
        if q.has(r"反推.*计划通过率|planned .*approval rates?") and q.has("shift|偏移"):
            field, unit = "planned_approval", "ratio"
        elif q.has("固定分数线|fixed.cutoff") and q.has("通过率|approval rate") and q.has("减|minus"):
            field, unit = "approval_at_cutoff", "ratio"
        elif q.has(r"absolute a/e deviation from 1|a/e.*与\s*1.*绝对偏差"):
            field = "absolute_ae_error"
        elif q.has("common sample size|共同样本量") and q.has("expectation|期望") and q.has("mean pd|预测"):
            field = "expected_bad_count"
        elif q.has("common sample size|共同样本量") and q.has("whole loan|取整") and q.has("cutoff|门槛"):
            field, unit = "approved_count", "count"
        else:
            return None
        if q.has("less than|smaller|fewer|低于|少于|subtract .* from"):
            raise Unavailable("Ambiguous direction")
        left, right = operands(q)
    week = q.weeks[0]
    rows = [q.get("weekly", model=m, week=week) for m in (left, right)]
    if rows[0]["n"] != rows[1]["n"] or rows[0]["n_bad"] != rows[1]["n_bad"]:
        raise Unavailable("Different populations")

    def read(row, index):
        if field == "interval_gap":
            return project(q, row, ("ci_low", "ci_high")[index])
        if field == "planned_approval":
            return q.calc("sub", row["approval_at_cutoff"], row["approval_shift"])
        if field == "absolute_ae_error":
            return abs(q.calc("sub", project(q, row, "ae_ratio"), 1))
        if field == "expected_bad_count":
            return project(q, row, "mean_pd")
        return project(q, row, "approval_at_cutoff")

    value = q.calc("sub", read(rows[0], 0), read(rows[1], 1))
    if field in ("approved_count", "expected_bad_count"):
        value = q.calc("mul", value, rows[0]["n"])
        if field == "approved_count":
            value = round(value)
    if q.has(PP) and unit != "ratio":
        raise Unavailable("Not a rate difference")
    plan = dict(op="subtract", field=field, left=left, right=right, week=week)
    result = q.answer(f"{field} ({left} − {right})", value, unit)
    return dict(result, plan=plan, trace=q.trace, route="comparison", mode="agent")
