"""Offline, read-only tools for the public aggregate risk study."""
import csv
import json
import math
import operator
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
MODELS = ("scorecard", "lgbm")
RULES = {
    "approval": "approval shift >= 2pp",
    "missing": "missing shift >= 10pp",
    "ae": "A/E out of band",
    "score_psi": "score PSI >= 0.10",
    "feature_psi": "feature PSI >= 0.25",
    "gini": "Gini significantly below valid",
}
LAGS = (13, 26, 39, 52)
OPS = {"add": operator.add, "sub": operator.sub, "mul": operator.mul, "div": operator.truediv}


def _schema(name, description, **props):
    parameters = {"type": "object", "properties": props, "additionalProperties": False,
                  "required": [k for k in props if k != "lag"]}
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": parameters}}


_model = {"type": "string", "enum": list(MODELS)}
_query = {"type": "string", "minLength": 1, "maxLength": 512}
SCHEMAS = [
    _schema("weekly", "One historical week. Rates are fractions; approval_shift = approval_at_cutoff minus planned rate.",
            model=_model, week={"type": "integer", "minimum": 0, "maximum": 91}),
    _schema("alert", "First qualifying alert from week 64 and when observable. Null means no signal. Lag defaults to 26.",
            model=_model, rule={"type": "string", "enum": list(RULES)},
            lag={"type": "integer", "enum": list(LAGS), "default": 26}),
    _schema("strategy", "Find strategy metrics by Chinese/English keywords or exact strategy:N reference. Rates are fractions.",
            query=_query),
    _schema("search", "Retrieve bilingual documentation on assumptions, scope and results by keywords or doc:id.",
            query=_query),
    _schema("calculate", "Arithmetic on two numbers a and b. For sub and div the first operand is a.",
            op={"type": "string", "enum": list(OPS)}, a={"type": "number"}, b={"type": "number"}),
]


def _validate(name, args):
    if not isinstance(name, str) or not isinstance(args, dict):
        raise ValueError("Expected tool name and object arguments")
    spec = next((s["function"]["parameters"] for s in SCHEMAS if s["function"]["name"] == name), None)
    if not spec:
        raise ValueError("Unknown tool")
    if args.keys() - spec["properties"].keys() or set(spec["required"]) - args.keys():
        raise ValueError(f"Invalid arguments for {name}; required: {spec['required']}")
    for key, value in args.items():
        cfg = spec["properties"][key]
        kind = cfg["type"]
        if kind == "string":
            ok = isinstance(value, str) and bool(value.strip()) and len(value) <= 512
        elif kind == "integer":
            ok = type(value) is int and cfg.get("minimum", value) <= value <= cfg.get("maximum", value)
        else:
            ok = type(value) in (int, float) and abs(value) < 1e308 and math.isfinite(value)
        if not ok or ("enum" in cfg and value not in cfg["enum"]):
            raise ValueError(f"Invalid {key} for {name}")


def _num(s):
    if s == "":
        return None
    if s in ("True", "False"):
        return s == "True"
    try:
        v = float(s)
    except ValueError:
        return s
    if not math.isfinite(v):
        raise ValueError("Non-finite measurement")
    return int(v) if v.is_integer() else v


@lru_cache(maxsize=3)
def _rows(file):
    with (DATA / file).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _weekly(model, week):
    row = next(r for r in _rows("monitoring_weekly.csv")
               if r["model"] == model and int(r["week_num"]) == week)
    item = {k: _num(v) for k, v in row.items()}
    item["ref"] = f"weekly:{model}:{week}"
    item["source"] = "monitoring_weekly.csv"
    item["text"] = (f"{model} week {week} ({'valid' if week < 64 else 'OOT'}): "
                    f"n={item['n']}, n_bad={item['n_bad']}, bad_rate={item['bad_rate']:.4%}, "
                    f"mean_pd={item['mean_pd']:.4%}, approval_at_cutoff={item['approval_at_cutoff']:.4%}, "
                    f"approval_shift={item['approval_shift'] * 100:+.4f} pp, "
                    f"score_psi={item['score_psi']:.6f}, gini={item['gini']:.6f}.")
    return item


def _alert(model, rule, lag=26):
    label = "LightGBM" if model == "lgbm" else "Scorecard"
    row = next(r for r in _rows("monitoring_alerts.csv")
               if r[""] == label and r["rule"] == RULES[rule])
    first = _num(row["first_week"])
    known = _num(row[f"known_at_week, lag {lag}"])
    msg = "no trigger" if first is None else f"event week {first}, observable week {known}"
    return {"ref": f"alert:{model}:{rule}:{lag}", "model": model, "rule": rule, "lag": lag,
            "first_week": first, "known_at_week": known, "needs_label": _num(row["needs_label"]),
            "weeks_flagged_before": _num(row["weeks_flagged_before"]),
            "source": "monitoring_alerts.csv",
            "text": f"{model} {RULES[rule]} (from week 64, lag {lag}): {msg}."}


def _calculate(op, a, b):
    try:
        result = OPS[op](a, b)
        if not math.isfinite(result):
            raise ValueError("Non-finite result")
    except ArithmeticError as exc:
        raise ValueError("Invalid calculation") from exc
    return {"ref": f"calc:{op}:{a}:{b}", "text": f"{op}({a}, {b}) = {result}", "value": result}


# Chinese metric aliases follow the published row numbers (starting at 1).
_ALIASES = [
    "风险偏好 目标坏账率上限", "评分卡 冠军 准入分数线",
    "评分卡 验证集 通过率", "评分卡 验证集 坏账率", "评分卡 测试期 通过率",
    "评分卡 测试期 坏账率", "历史政策 全批 验证集 坏账率", "挑战者 目标坏账率 分数线 lgbm",
    "挑战者 目标坏账率 通过率 验证集 lgbm", "挑战者 同通过率 分数线 lgbm",
    "验证集 减少坏账笔数", "验证集 坏账相对降幅", "验证集 同通过率 坏账率变化",
    "换入 坏账率 验证集", "换出 坏账率 验证集", "测试期 减少坏账笔数",
    "测试期 坏账率变化", "全批 实际损失率 验证集", "评分卡 实际损失率 验证集",
    "验证集 预期损失率", "测试期 评分卡 预期实际损失比", "测试期 挑战者 预期实际损失比 lgbm",
    "标签滞后 假设", "评分卡 13周 校准", "挑战者 13周 校准", "评分卡 26周 校准", "挑战者 26周 校准",
    "评分卡 最早校准周", "挑战者 最早校准周", "评分卡 校准前敞口", "挑战者 校准前敞口",
    "冠军挑战者 测试周期 试验时长", "利润最大 通过率", "利润代价 目标", "收入兑现四分之一 利润最大 通过率",
]


@lru_cache(maxsize=2)
def _corpus(name):
    if name == "search":
        return json.loads((DATA / "cards.json").read_text(encoding="utf-8"))
    rows = _rows("strategy_key_numbers.csv")
    return [{"ref": f"strategy:{i}", "source": "strategy_key_numbers.csv", **r,
             "value": _num(r["value"]), "text": f"{alias} | {r['section']} / {r['metric']}: {r['value']}"}
            for i, (r, alias) in enumerate(zip(rows, _ALIASES, strict=True), 1)]


def _tokens(text):
    text = text.casefold().replace("lightgbm", "lgbm").replace("validation", "valid")
    for part in re.findall(r"[a-z]+|\d+|[\u3400-\u9fff]+", text):
        if "\u3400" <= part[0] <= "\u9fff":
            yield from (part[i:i+2] for i in range(len(part)-1))
        elif part not in {"the", "in", "a", "what", "is", "on", "was", "of", "for", "and", "to", "at"}:
            yield part


def _retrieve(name, query):
    docs = _corpus(name)
    query = query.strip().casefold()
    if query.startswith(("strategy:", "doc:")):
        return [d.copy() for d in docs if d["ref"] == query]
    words = set(_tokens(query))
    sets = [set(_tokens(d["text"])) for d in docs]
    if name == "search":
        for d, bag in zip(docs, sets):
            bag.add(d["ref"].split(":")[1])
    df = Counter(t for tokens in sets for t in tokens)
    scored = []
    for d, bag in zip(docs, sets):
        score = sum(math.log((len(docs)+1)/df[t]) for t in sorted(words & bag))
        if len(query) > 1 and query in d["text"].casefold():
            score += 8
        if score:
            scored.append((score, d))
    scored.sort(key=lambda pair: -pair[0])
    return [d.copy() for _, d in scored[:4]]


def call(name: str, args: dict) -> dict:
    """Return bounded, JSON-serializable evidence. No SQL, files or URLs from callers."""
    _validate(name, args)
    if name in {"strategy", "search"}:
        return {"items": _retrieve(name, args["query"])}
    func = {"weekly": _weekly, "alert": _alert, "calculate": _calculate}[name]
    return {"items": [func(**args)]}
