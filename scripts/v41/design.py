"""Inputs for an offline wording study. No assistant code or reference values in prompts."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "reports/v41"
SPEC = [
    ("scorecard", 14, 19, "pooled observed bad rate, treating all loans as one group"),
    ("lgbm", 44, 50, "simple unweighted average of weekly bad rates"),
    ("lgbm", 66, 72, "total count of bad loans"),
    ("scorecard", 76, 82, "median of weekly Gini coefficients"),
    ("scorecard", 28, 34, "mean predicted PD weighted by weekly sample size"),
    ("lgbm", 58, 61, "week number with highest score PSI"),
    ("lgbm", 34, 40, "week number with lowest approval rate at the fixed cutoff"),
    ("scorecard", 55, 60, "total number of non-defaulted loans"),
    ("lgbm", 20, 26, "week number with the highest Gini among weeks with at least 110 bad loans"),
    ("scorecard", 64, 70, "week number with lowest score PSI among weeks with fewer than 90 bad loans"),
    ("scorecard", 24, 30, "approval rate in the week with the second lowest Gini"),
    ("lgbm", 32, 39, "mean PD in the week with the third highest actual bad rate"),
    ("scorecard", 4, 10, "Gini in the week with the highest approval rate"),
    ("lgbm", 79, 86, "sample size in the week with the highest score PSI"),
    ("scorecard", 48, 54, "weekly bad rate in the week with the lowest mean PD"),
    ("lgbm", 72, 78, "total sample size for weeks with strictly more than 200 bad loans"),
    ("scorecard", 81, 89, "pooled bad rate after excluding the week with the highest sample size"),
    ("lgbm", 12, 18, "absolute gap between highest and lowest average PD in percentage points"),
    ("scorecard", 35, 41, "number of weeks where actual bad rate exceeded mean PD"),
    ("lgbm", 49, 55, "week number where the A/E ratio was closest to 1"),
    ("scorecard", 68, 74, "share of all bad loans in this period that occurred in week 72, as a decimal"),
    ("lgbm", 75, 81, "week number with largest week-over-week increase in approval rate, using only adjacent pairs within this period, return the later week"),
    ("scorecard", 22, 29, "equal-weight mean of weekly Gini excluding the highest and lowest Gini weeks"),
    ("lgbm", 62, 69, "difference between pooled and unweighted weekly bad rates in percentage points, pooled minus unweighted"),
]
PROMPT = """Write two natural versions of one question for a credit analyst who uses weekly reports.
Return JSON keys zh (Simplified Chinese) and en (English). Both must ask for exactly the specified result.
Mention the model and inclusive week numbers in each question. Translate scorecard as 评分卡 and bad loans as 坏样本.
Keep PD, A/E, Gini and PSI unchanged. No answer, no explanation, no extra assumptions. Use varied concise phrasing."""
SCHEMA = dict(type="object", properties={k: dict(type="string") for k in ("zh", "en")},
              required=["zh", "en"], additionalProperties=False)


def task(spec):
    model, a, b, goal = spec
    name = "LightGBM" if model == "lgbm" else "scorecard"
    return f"Model: {name}. Weeks {a} through {b}. Requested result: {goal}."


def collect(client, destination):
    if not client.local:
        raise ValueError("Local server required")
    with destination.open("x", encoding="utf8") as f:
        for i, spec in enumerate(SPEC, 1):
            messages = [dict(role="system", content=PROMPT), dict(role="user", content=task(spec))]
            raw, usage = client.send(messages, schema=SCHEMA)
            print(json.dumps(dict(id=i, task=task(spec), raw=raw, usage=usage),
                             ensure_ascii=False), file=f, flush=True)
