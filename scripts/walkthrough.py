"""Read-only lesson. Replay the archived V3 baseline and inspect a pair of answers."""

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from riskagent.calibrate import audit
from riskagent.grading import grade
from riskagent.pipeline import read_rows
from riskagent.release import DEST, evaluate
from riskagent.study import paired, score, stable


def explain(label, row):
    result = row["result"]
    print(f"  {label} · {result['route']} · 记录中的模型请求 {result['calls']} 次")
    if "plan" in result:
        print("    模型计划", result["plan"])
    for i, step in enumerate(result["trace"], 1):
        print(f"    {i}. {step['tool']}", step["args"])
        if step.get("error"):
            print("       ", step["error"])
        for item in step["items"]:
            print("       ", item["ref"], item["text"])
    print("    回答", result["answer"] or result.get("error", "未返回正文"))
    print("    判分", row["grade"]["reason"])


def main():
    parser = argparse.ArgumentParser(description="回放冻结的 V3。全程离线，不改原始记录。")
    parser.add_argument("ids", nargs="*", type=str.upper, default=["F016", "F025"])
    parser.add_argument("--model", choices=["main", "small"], default="main")
    args = parser.parse_args()
    baseline = read_rows(DEST / f"baseline-{args.model}" / "results.jsonl")
    archived = read_rows(DEST / f"hybrid-{args.model}" / "results.jsonl")

    # evaluate passes only the question to the rules. The original model reply
    # is reused for any fallback, so no live model or network is needed.
    replay = evaluate(baseline)
    if list(map(stable, replay)) != list(map(stable, archived)):
        raise SystemExit("回放与归档不一致，请先运行 python -m riskagent.release verify")
    index = {r["case"]["id"]: i for i, r in enumerate(baseline)}
    print("V3 离线回放 ·", args.model, "· 本次模型请求 0 次")
    for qid in args.ids:
        if qid not in index:
            parser.error("请使用最终留出集的题号 F001 至 F032")
        i = index[qid]
        row = replay[i]
        case, result = row["case"], row["result"]
        print(f"\n{qid}　{case['question']}")
        explain("基线", baseline[i])
        explain("混合系统", row)
        print("  评分依据", case["expected"]["rubric"])
        print("  逐项检查", row["grade"]["checks"])
        if row["grade"]["passed"] is True and case["expected"]["refs"]:
            stripped = grade(case, dict(result, refs=[]))
            print(
                "  练习 · 仅清空答案引用后再评分",
                f"task_passed={stripped['task_passed']}, passed={stripped['passed']}",
            )

    old, new = score(baseline), score(replay)
    print(f"\n数值命中 {old['correct']}/{old['numeric']} → {new['correct']}/{new['numeric']}")
    diff = paired(baseline, replay)
    print("共同答对 / 新增 / 丢失 / 都错", *(diff[k] for k in ("both", "gain", "loss", "neither")))
    print("混合系统路由", new["routes"])
    print("通过 / 未通过 / 待审", new["passed"], new["failed"], new["pending"])
    print("双裁判均只复核 7B 方案的定性回答")
    for name in ("main", "small"):
        votes = Counter(v["passed"] for v in read_rows(DEST / f"judge-{name}.jsonl"))
        print(f"  {name} 判通过 {votes[True]}，判未通过 {votes[False]}，无效 {votes[None]}")
    print("  一致性", audit())


if __name__ == "__main__":
    main()
