"""Optional local planner. Interpret a bounded expression, never execute model code."""

import argparse
import ast
import json
import operator
import time

from .agent import Chat, record
from .preflight import inspect_question
from .quant import PP, Query
from .tools import RULES
from .typed import WEEK

SCHEMA = record(
    formula={"type": "string"}, unit={"enum": ["ratio", "pp", "number", "count", "week", "none"]}
)
PROMPT = """Translate the user's aggregate analysis into ONE scalar formula. No prose.
Use only these table lookups (case-sensitive). Database values are hidden.
scorecard(week).field or lgbm(week).field for weeks 0..91. Fields:
n (loan count), n_bad (bad count), bad_rate (observed), mean_pd (predicted),
gini, ci_low, ci_high (Gini confidence bounds), score_psi, ae_ratio, z,
approval_at_cutoff (approval rate), approval_shift (approval rate minus plan).
alert("scorecard" or "lgbm", rule, lag).field returns first_week (trigger),
known_at_week (observable) or weeks_flagged_before. Rule is a quoted string:
"ae", "gini", "missing", "approval", "score_psi", "feature_psi". Lag is
13,26,39,52 weeks, default 26. Alert dates may themselves be used as week inputs.
Grammar: decimal constants, parentheses, + - * /, abs(x), min(a,b,...),
max(a,b,...), mean(a,b,...), sum(a,b,...), (x if a > b else y).
Expand each week explicitly. No other functions, subscripts, lists, variables or assignment.
Use raw decimal rates. For percentage points choose unit pp and DO NOT multiply by 100:
the executor converts units. Count loans in count, time in week, indices and multiples
in number, rates and relative changes in ratio. Respect subtraction order and base.
Never invent measurements. For unsupported requests return empty formula and unit none.
Return JSON only, for example {"formula":"scorecard(5).n + scorecard(8).n","unit":"count"}."""

OPS = {ast.Add: "add", ast.Sub: "sub", ast.Mult: "mul", ast.Div: "div"}
COMPARE = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge}
ALERT_FIELDS = {"first_week", "known_at_week", "weeks_flagged_before"}


class Expression:
    """Dispatch on syntax nodes only. No arbitrary attributes, names or callables."""

    def __init__(self, query):
        self.q = query

    def read(self, call, field):
        args = call.args
        name = call.func.id if isinstance(call.func, ast.Name) and not call.keywords else None
        if name in ("lgbm", "scorecard") and len(args) == 1 and field in WEEK:
            week = self.value(args[0])
            return self.q.get("weekly", model=name, week=week)[field]
        if name == "alert" and len(args) in (2, 3) and field in ALERT_FIELDS:
            if not all(isinstance(arg, ast.Constant) for arg in args):
                raise ValueError("Literal alert arguments required")
            model, rule, *lag = [arg.value for arg in args]
            if rule not in RULES:
                raise ValueError("Unknown alert rule")
            return self.q.get("alert", model=model, rule=rule, lag=lag[0] if lag else 26)[field]
        raise ValueError("Unknown projection")

    def value(self, node):
        calc = self.q.calc
        if (
            isinstance(node, ast.Constant)
            and type(node.value) in (int, float)
            and abs(node.value) < 1e9
        ):
            return node.value
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Call):
            value = self.read(node.value, node.attr)
            if type(value) not in (int, float):
                raise ValueError("No numeric observation")
            return value
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            return calc(OPS[type(node.op)], self.value(node.left), self.value(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return calc("sub", 0, self.value(node.operand))
        if isinstance(node, ast.IfExp) and isinstance(node.test, ast.Compare):
            test = node.test
            if len(test.ops) == 1 and type(test.ops[0]) in COMPARE:
                choose = COMPARE[type(test.ops[0])](
                    self.value(test.left), self.value(test.comparators[0])
                )
                return self.value(node.body if choose else node.orelse)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            name = node.func.id
            values = [self.value(arg) for arg in node.args]
            if name == "abs" and len(values) == 1:
                return abs(values[0])
            if name in ("min", "max") and values:
                return (min if name == "min" else max)(values)
            if name in ("sum", "mean") and values:
                total = values[0]
                for value in values[1:]:
                    total = calc("add", total, value)
                return total if name == "sum" else calc("div", total, len(values))
        raise ValueError("Unsupported expression")


def execute(question, plan):
    q = Query(question)
    try:
        formula, unit = plan["formula"], plan["unit"]
        if (
            not isinstance(formula, str)
            or not 0 < len(formula) <= 1000
            or unit not in SCHEMA["properties"]["unit"]["enum"]
            or unit == "none"
        ):
            raise ValueError("No supported formula")
        tree = ast.parse(formula.strip(), mode="eval")
        if sum(1 for _ in ast.walk(tree)) > 180:
            raise ValueError("Formula too large")
        value = Expression(q).value(tree.body)
        if not q.refs:
            raise ValueError("No data source")
        if q.has(PP) != (unit == "pp"):
            raise ValueError("Percentage-point unit mismatch")
        if unit == "pp":
            value = q.calc("mul", value, 100)
            formula = f"({formula}) × 100"
        # The program already specifies the output unit.
        result = q.answer(formula, value, unit)
        if result is None:
            raise ValueError("Invalid output unit")
    except (SyntaxError, ValueError, KeyError, TypeError, ArithmeticError, RecursionError) as exc:
        result = dict(
            status="insufficient",
            value=None,
            unit="none",
            refs=q.refs,
            answer="计算计划无法验证，需复核。 / Unable to verify this calculation.",
            reason=str(exc)[:100],
        )
    return dict(result, mode="agent", route="program", plan=plan, trace=q.trace)


def ask(question):
    decision = inspect_question(question)
    if decision is not None:
        return decision
    client = Chat()
    if not client.local:
        raise ValueError("Use a local model endpoint")
    start = time.monotonic()
    text, usage = client.send(
        [dict(role="system", content=PROMPT), dict(role="user", content=question)], SCHEMA
    )
    try:
        plan = json.loads(text)
    except (ValueError, TypeError):
        plan = {}
    return dict(
        execute(question, plan),
        calls=1,
        model=client.model,
        usage=usage,
        seconds=round(time.monotonic() - start, 3),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    print(json.dumps(ask(parser.parse_args().question), ensure_ascii=False, indent=2))
