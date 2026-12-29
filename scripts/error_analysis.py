"""Paired V3 error audit. Read the frozen files; never infer or overwrite scores."""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from riskagent.grading import grade
from riskagent.release import DEST, read_rows
from riskagent.report import CHECKS, TASKS
from riskagent.study import check_trace


def checked(rows):
    index = {}
    for row in rows:
        case, r = row["case"], row["result"]
        key = case["id"]
        if key in index:
            raise ValueError("duplicate " + key)
        check_trace(r)
        if grade(case, r) != row["grade"]:
            raise ValueError("unexpected score " + key)
        index[key] = row
    return index


def compare(before, after):
    a, b = checked(before), checked(after)
    if not a or a.keys() != b.keys():
        raise ValueError("Unpaired IDs")
    records = []
    for key, old in a.items():
        new = b[key]
        c = old["case"]
        if c != new["case"]:
            raise ValueError("Question or reference changed " + key)
        if c["expected"]["value"] is None:
            continue
        records.append(
            dict(
                id=key,
                lang=c["lang"],
                category=c["category"],
                before=old["grade"]["task_passed"],
                after=new["grade"]["task_passed"],
                failed=[k for k, x in new["grade"]["checks"].items() if x is False],
                route=new["result"]["route"],
                missing=new["grade"]["missing_refs"],
                expected=c["expected"],
                result=new["result"],
            )
        )
    if not records:
        raise ValueError("No numerical cases")
    return records


def outcomes(rows):
    return (
        sum(r["before"] for r in rows),
        sum(r["after"] for r in rows),
        sum(not r["before"] and r["after"] for r in rows),
        sum(r["before"] and not r["after"] for r in rows),
    )


def load(model):
    return compare(
        *(
            read_rows(DEST / f"{group}-{model}" / "results.jsonl")
            for group in ("baseline", "hybrid")
        )
    )


def metric(x):
    return "无数值" if x["value"] is None else f"{x['value']:.8g} {x['unit']}"


def markdown(model="main"):
    rows = load(model)
    name = {"main": "Qwen2.5-Coder 7B", "small": "Qwen2.5 0.5B"}[model]
    lines = [
        "# V3 数值错例复盘 · " + name,
        "",
        "按最终留出集中的同一道数值题配对。判定要求状态正确、正文非空、主数值和单位正确。定性题另行复核。",
        "",
        "| 分组 | 题数 | 工具基线命中 | 混合系统命中 | 新增命中 | 丢失命中 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    groups = [("全部", rows)]
    for field in ("lang", "category"):
        for val in dict.fromkeys(r[field] for r in rows):
            groups.append(
                (
                    {"en": "英文", "zh": "中文"}.get(val, TASKS.get(val, val)),
                    [r for r in rows if r[field] == val],
                )
            )
    for title, part in groups:
        a, b, g, l = outcomes(part)
        lines.append(f"| {title} | {len(part)} | {a} | {b} | {g} | {l} |")
    misses = [r for r in rows if not r["after"]]
    evidence = sum(bool(set(r["failed"]) & {"tools", "refs", "grounded"}) for r in misses)
    losses = [r["id"] for r in rows if r["before"] and not r["after"]]
    lines += [
        "",
        f"原先命中而后丢失的题共 {len(losses)} 道。" + ("、".join(losses) if losses else ""),
        f"混合系统有 {len(misses)} 道数值题未命中，其中 {evidence} 道也未通过工具或引用检查。各检查可能同时失败，不能相加当作错题数。",
        "",
        "| 题号 | 路由 | 参考值 | 系统输出 | 未通过的检查 | 缺少的引用 |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        if r["failed"]:
            failures = "、".join(CHECKS[k] for k in r["failed"])
            refs = "、".join(r["missing"]) or "—"
            lines.append(
                f"| {r['id']} | {r['route']} | {metric(r['expected'])} | {metric(r['result'])} | {failures} | {refs} |"
            )
    lines += [
        "",
        "[打开交互报告](../release/index.html)，选择对应模型后按题号查证。缺少引用只说明证据检查未通过，不能据此推断错误的唯一原因。",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model", choices=("main", "small"), default="main")
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    report = markdown(a.model)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        with a.out.open("x", encoding="utf8") as f:
            f.write(report)
    else:
        print(report)
