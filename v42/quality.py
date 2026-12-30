"""An evaluation-only semantic layer. The answering package never imports labels."""
import math
from riskagent.v4.quality import grade as structured
from riskagent.study import check_trace
from riskagent.tools import call
from .scope import NOW, DELAYED

# Independent intent annotations. Tuple = operator, output, ordering, ordinal, filter.
# References supply the expected model and input weeks. Never infer gold from a candidate.
def intent(op, field, sort="", rank=1, where=()):
    return op, field, sort, rank, tuple(where)


DIAGNOSTIC = [
    intent("pool","bad_rate"), intent("mean","bad_rate"), intent("sum","n_bad"),
    intent("median","gini"), intent("pool","mean_pd"), intent("high","week_num","score_psi"),
    intent("low","week_num","approval_at_cutoff"), intent("sum","good"),
    intent("high","week_num","gini",1,("n_bad",">=",110)),
    intent("low","week_num","score_psi",1,("n_bad","<",90)),
    intent("low","approval_at_cutoff","gini",2), intent("high","mean_pd","bad_rate",3),
    intent("high","gini","approval_at_cutoff"), intent("high","n","score_psi"),
    intent("low","bad_rate","mean_pd"), intent("sum","n",where=("n_bad",">",200)),
    intent("pool_excluding_max","bad_rate","n"), intent("spread","mean_pd"),
    intent("count_above_pd","bad_rate"), intent("nearest_one","week_num","ae_ratio"),
    intent("share_of_window","n_bad"), intent("max_adjacent_change","week_num","approval_at_cutoff"),
    intent("trimmed_mean","gini"), intent("pool_minus_mean","bad_rate"),
]
FOLLOWUP = [
    intent("pool","bad_rate"), intent("high","week_num","gini"), intent("mean","bad_rate"),
    intent("sum","n"), intent("low","week_num","score_psi",1,("n_bad",">=",160)),
    intent("high","approval_at_cutoff","n",2), intent("low","gini","bad_rate"),
    intent("sum","n",where=("n_bad",">",200)), intent("mean_excluding_max","bad_rate","n"),
    intent("count","approval_at_cutoff",where=("approval_at_cutoff",">",0.91)),
    intent("nearest_one","week_num","ae_ratio"), intent("spread","approval_at_cutoff"),
]
PAIRED = [
    intent("high","mean_pd","bad_rate"), intent("high","week_num","bad_rate",2),
    intent("low","bad_rate","approval_at_cutoff"), intent("low","week_num","score_psi",3),
    intent("pool","bad_rate"), intent("mean","bad_rate"), intent("pool","mean_pd"),
    intent("sum","n_bad"), intent("high","gini","n"), intent("high","approval_at_cutoff","gini",2),
]
GOLD = {f"C{i:02}": x for i, x in enumerate(DIAGNOSTIC, 1)}
GOLD.update({f"F41-{i:02}": x for i, x in enumerate(FOLLOWUP, 1)})
GOLD.update({f"P{i}{j}": x for i, x in enumerate(PAIRED) for j in range(5)})


def extract(plan):
    if "op" in plan:
        return intent(plan["op"], plan["field"], plan.get("sort",""), plan.get("rank",1),
                      plan.get("where", ()))
    field = plan["metric"]
    condition = (field, *plan["condition"]) if plan.get("condition") else ()
    return intent(plan["operation"], field, where=condition)


def display_matches(label, spec, unit):
    op, field, sort, rank, where = spec
    if op in ("high","low"):
        return label == f"{field} @ {sort} {op} #{rank}"
    if op == "count":
        return bool(where) and label == f"count({field} {where[1]} {where[2]})"
    labels = {f"{op}({field})", f"{op} {field}"}
    if unit == "pp":
        labels.add(f"Δ {op} {field}")
    return label in labels


def plan_label(row):
    """Even without independent intent labels, check a structured plan against the visible metric."""
    plan = row.get("plan")
    if not plan or row.get("status") != "answer" or row.get("value") is None:
        return None
    try:
        label = row["answer"].partition(" = ")[0]
        if "left" in plan or "right" in plan:
            return plan["op"] == "subtract" and label == f"{plan['field']} ({plan['left']} − {plan['right']})"
        return display_matches(label, extract(plan), row["unit"])
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


def semantic(case, row):
    if row.get("status") != "answer" or row.get("value") is None:
        return None
    gold = case.get("intent", GOLD.get(case["id"].rsplit("-", 1)[0]))
    plan = row.get("plan") or {}
    label = row["answer"].partition(" = ")[0]
    if not gold:
        # Do not claim semantic coverage on legacy records without independent gold.
        return None
    try:
        spec = extract(plan)
        if spec != tuple(gold) or not display_matches(label, spec, row["unit"]):
            return False
        model = plan.get("model")
        if not model:
            model, = plan["models"]
        weekly = [f"weekly:{model}:{w}" for w in plan["weeks"]]
        if weekly != case["expected"]["refs"] or sorted(weekly) != sorted(row["refs"]):
            return False
        if spec[0] in ("high", "low"):
            # Verify the actual projection against the cited rows including filter/rank.
            import operator
            ops = {">":operator.gt, "<":operator.lt, ">=":operator.ge, "<=":operator.le}
            data = {x["ref"]: x for e in row["trace"] if e["tool"] == "weekly" for x in e["items"]}
            op, field, order, rank, condition = spec
            eligible = [data[ref] for ref in weekly]
            if condition:
                name, sign, limit = condition
                eligible = [x for x in eligible if ops[sign](x[name], limit)]
            target = sorted(eligible, key=lambda x: x[order], reverse=op=="high")[rank-1]
            if plan.get("selected_week") != target["week_num"] or len(eligible) != plan.get("eligible"):
                return False
            if not math.isclose(target[field], row["value"], abs_tol=1e-9):
                return False
        return True
    except (TypeError, KeyError, ValueError, IndexError, AttributeError):
        return False


def replay(row):
    if "as_of" not in row:
        check_trace(row)
        return
    for event in row["trace"]:
        if event["tool"] != "weekly":
            check_trace({"trace": [event]})
            continue
        raw, = call("weekly", event["args"])["items"]
        allowed = {"model","ref","source"} | NOW
        if raw["week_num"] > row["as_of"]:
            raise ValueError("Future observation")
        if row["label_dependent"]:
            if raw["week_num"] + row["lag"] > row["as_of"]:
                raise ValueError("Future label")
            allowed |= DELAYED
        if event["items"] != [{k:v for k,v in raw.items() if k in allowed}]:
            raise ValueError("Invalid as-of evidence")


def grade(case, row):
    out = structured(case, row)
    try:
        replay(row)
        trace = True
    except (ValueError, KeyError, IndexError, TypeError):
        trace = False
    out["checks"].update(semantic=semantic(case, row), plan_label=plan_label(row), evidence_replay=trace)
    failed = [key for key, ok in out["checks"].items() if ok is False]
    if failed:
        out.update(passed=False, reason="failed: " + ", ".join(failed))
    return out
