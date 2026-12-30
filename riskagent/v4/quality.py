"""Strict structured score plus a separate display contract for numeric answers."""
import math
import re
from ..grading import grade as structured

SUFFIXES = {"ratio": ("%", ""), "number": ("",), "pp": ("pp", "个百分点"),
            "week": ("周", "weeks", "week"), "count": ("笔", "loans", "loan"),
            "score": ("分", "points")}
DISPLAY = re.compile(
    r"[^=\n]+ = (?P<num>[+−-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)"
    r"\s*(?P<suffix>%|pp|个百分点|周|weeks?|笔|loans?|分|points)? \((?P<refs>[^()\n]+)\)"
)


def consistent(row):
    if row.get("status") != "answer" or row.get("value") is None:
        return None
    body, value, unit = row.get("answer"), row["value"], row.get("unit")
    if not isinstance(body, str) or type(value) not in (float, int) or not math.isfinite(value):
        return False
    m = DISPLAY.fullmatch(body)
    if not m or (m["suffix"] or "") not in SUFFIXES.get(unit, ()):
        return False
    if row.get("refs") and m["refs"] != ", ".join(row["refs"]):
        return False
    raw = m["num"].replace("−", "-")
    # Use the exact renderer's precision. A rounded decimal must not mask a 100x unit error.
    expected = f"{value:.6%}"[:-1] if m["suffix"] == "%" else f"{value:.9g}"
    return raw == expected


def grade(case, result):
    score = structured(case, result)
    ok = consistent(result)
    score["checks"]["display"] = ok
    if ok is False:
        score["passed"] = False
        score["reason"] = "failed: " + ", ".join(k for k,v in score["checks"].items() if v is False)
    return score
