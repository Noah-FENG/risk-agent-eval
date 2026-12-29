"""Offline, open-set regression on the published 164 cases. No model calls."""

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from riskagent import extended, guarded
from riskagent.grading import grade
from riskagent.pipeline import ROOT, read_rows
from riskagent.study import check_trace


def inspect_cases():
    for source in ("cases", "holdout", "final"):
        for case in read_rows(ROOT / "benchmark" / (source + ".jsonl")):
            q = case["question"]
            old = guarded.ask(q, offline=True)
            new = extended.ask(q, offline=True)
            for answer in (old, new):
                if answer["calls"]:
                    raise RuntimeError("Offline replay attempted a model call")
                check_trace(answer)
            old_grade, new_grade = grade(case, old), grade(case, new)
            yield dict(
                id=case["id"],
                source=source,
                numeric=case["expected"]["value"] is not None,
                old=old,
                new=new,
                before=old_grade,
                after=new_grade,
            )


def render(entries):
    rows = list(entries)
    ids = [r["id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate question identifiers")
    texts = [
        "# 公开题离线回归",
        "",
        "对比 V3.1 与数值扩展版，使用相同的离线选项。没有模型回退，也不读取缓存答案。"
        "本轮开发已参考错例，以下数据只用于检查修复与退步。原留出实验和简历成绩不变。",
        "",
        "| 来源 | 数值题 | V3.1 通过 | 扩展版通过 | 新增通过 | 丢失通过 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for group, label in [
        ("cases", "初始题"),
        ("holdout", "第二批"),
        ("final", "第三批"),
        (None, "合计"),
    ]:
        part = [r for r in rows if r["numeric"] and (not group or r["source"] == group)]
        pairs = Counter((r["before"]["passed"], r["after"]["passed"]) for r in part)
        gain, loss, same = pairs[False, True], pairs[True, False], pairs[True, True]
        texts.append(f"| {label} | {len(part)} | {same + loss} | {same + gain} | {gain} | {loss} |")
    changes = [
        r
        for r in rows
        if not r["numeric"]
        and any(r["old"][k] != r["new"][k] for k in ("status", "answer", "unit", "value", "refs"))
    ]
    texts += [
        "",
        "按完整规则检查数值、单位、工具和引用。"
        f"另有 {sum(not r['numeric'] for r in rows)} 道定性题，其中 {len(changes)} 道的状态、文字、单位、数值或引用改变。"
        "定性答案仍需人工判断。",
        "",
        "## 数值题判定变化",
        "",
        "| 题号 | 原输出 | 新输出 | 新判定 |",
        "|---|---|---|---|",
    ]
    for r in rows:
        if r["numeric"] and r["before"]["passed"] != r["after"]["passed"]:

            def show(a):
                return f"{a['value']:.8g} {a['unit']}" if a["value"] is not None else a["status"]

            texts.append(
                f"| {r['id']} | {show(r['old'])} | {show(r['new'])} | {r['after']['reason']} |"
            )
    return "\n".join(texts) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = render(inspect_cases())
    if args.out:
        args.out.parent.mkdir(exist_ok=True, parents=True)
        with args.out.open("x", encoding="utf-8") as f:
            f.write(result)
    else:
        print(result)
