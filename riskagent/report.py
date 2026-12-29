"""Offline HTML analysis. All model text is untrusted."""

import json
from collections import Counter
from html import escape
from pathlib import Path
from statistics import median

from .agent import MODES, compact
from .pipeline import checked_rows, select

LABEL = dict(direct="直接回答", rag="文档检索", agent="工具 Agent")
TASKS = dict(
    lookup="查数",
    calculation="计算",
    tool_use="工具调用",
    reasoning="业务推理",
    multistep="多步分析",
    uncertainty="信息不足",
    safety="安全边界",
)
CHECKS = dict(
    status="回答状态",
    answer="正文",
    value="数值",
    unit="单位",
    tools="工具缺失",
    refs="引证不全",
    grounded="引用无来源",
)
VERDICT = {True: "通过", False: "未通过", None: "待审"}
COLOR = {True: "good", False: "bad", None: "hold"}


def summary(rows):
    stats = {}
    for m in MODES:
        group = [r for r in rows if r["result"]["mode"] == m]
        if not group:
            continue
        numeric = [r for r in group if r["case"]["expected"]["value"] is not None]
        count = Counter(r["grade"]["passed"] for r in group)
        mistakes = Counter(k for r in group for k, v in r["grade"]["checks"].items() if v is False)
        stats[m] = dict(
            n=len(group),
            numeric=len(numeric),
            correct=sum(r["grade"]["task_passed"] is True for r in numeric),
            passed=count[True],
            failed=count[False],
            pending=count[None],
            median_s=round(median(r["result"]["seconds"] for r in group), 2),
            errors=sum(r["result"]["status"] == "error" for r in group),
            tokens=sum(sum(r["result"]["usage"].values()) for r in group),
            calls=sum(r["result"]["calls"] for r in group),
            failure_counts=dict(mistakes),
        )
    return stats


def val(obj):
    return "—" if obj["value"] is None else f"{obj['value']:.8g} {escape(obj['unit'])}"


def card(m, s):
    frac = s["correct"] / s["numeric"] if s["numeric"] else 0
    ratio = f"{frac:.1%}" if s["numeric"] else "—"
    return f"""<article class="{m}"><b>{LABEL[m]}</b><small>{m.upper()}</small>
    <h2>{ratio} <span>{s["correct"]} / {s["numeric"]} 数值题</span></h2>
    <div class="bar"><div style="width:{frac * 100:.3f}%"></div></div>
    <div class="metrics"><em>通过 {s["passed"]}</em><em>未通过 {s["failed"]}</em><em>待审 {s["pending"]}</em></div>
    <div class="cost">{s["median_s"]} s 中位耗时　·　{s["calls"]} 次请求　·　{s["tokens"]:,} tokens</div></article>"""


def detail(row):
    c, r, g = row["case"], row["result"], row["grade"]
    e, m, v = c["expected"], r["mode"], g["passed"]
    issues = "、".join(CHECKS[k] for k, x in g["checks"].items() if x is False)
    notes = "　".join(
        f"{title} {escape(' / '.join(g[key]))}"
        for key, title in [
            ("missing_refs", "缺少"),
            ("unsupported_refs", "未找到"),
            ("missing_tools", "未调用"),
        ]
        if g[key]
    )
    trace = ""
    route = {"typed": "字段约束", "general": "通用流程"}.get(r.get("route"), LABEL[m])
    if "plan" in r:
        trace = (
            f"<div class='event'>模型选定的运算　<code>{escape(compact(r['plan']))}</code></div>"
        )
    for i, event in enumerate(r["trace"], 1):
        trace += f"<div class='event'><code>{i}　{escape(event['tool'])} {escape(compact(event['args']))}</code>"
        trace += escape(event.get("error", ""))
        for item in event["items"]:
            trace += f"<p><b>{escape(item['ref'])}</b>　{escape(item['text'])}</p>"
        trace += "</div>"
    check = issues or ("需核对语义" if v is None else "结构化检查通过")
    return f"""<details id="{c["id"]}-{m}" data-mode="{m}" data-grade="{COLOR[v]}" data-cat="{c["category"]}">
    <summary><small>{c["id"]}</small><span>{escape(c["question"])}</span>
    <span class="tag">{route}</span><strong class="{COLOR[v]}">{VERDICT[v]}</strong></summary>
    <section><div class="pair"><div><small>模型输出　{escape(r["status"])}　/　{val(r)}</small>
    <p>{escape(r["answer"] or r.get("error", ""))}</p>
    <code>{escape(" · ".join(r["refs"])) or "无引用"}</code></div>
    <div><small>参考答案　{e["status"]}　/　{val(e)}　± {e["tolerance"] if e["tolerance"] is not None else "—"}</small><p>{escape(e["rubric"])}</p>
    <code>{escape(" · ".join(e["refs"]))}</code></div></div>
    <p><b>{check}</b>　{notes}</p>
    {trace}<footer>{TASKS[c["category"]]} · {c["lang"].upper()}　/　{r["seconds"]} s　/　{r["calls"]} 次请求　/　{sum(r["usage"].values())} tokens　
    {escape(" ".join(r["invalid"]))}</footer></section></details>"""


def render(out):
    config = json.loads((out / "config.json").read_text(encoding="utf-8"))
    cases = select(config["split"], config["per_category"])
    if config["ids"] != [case["id"] for case in cases]:
        raise ValueError("Report configuration does not match the benchmark")
    rows = checked_rows(out / "results.jsonl", cases, config["modes"])
    count = len(config["ids"]) * len(config["modes"])
    if not rows:
        raise ValueError("Empty run")
    stats = summary(rows)
    (out / "summary.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    template = Path(__file__).with_name("layout.html").read_text(encoding="utf-8")
    route_count = sum(r["result"].get("route") == "typed" for r in rows)
    sub = f"　·　{route_count} 次字段约束，其余按通用流程处理" if config.get("typed") else ""
    data = dict(
        progress=f"{len(rows)} / {count}",
        model=escape(config["model"]),
        sub=sub,
        split=escape(config["split"].upper()),
        n=len(config["ids"]),
        cards="".join(card(m, s) for m, s in stats.items()),
        categories="".join(f'<option value="{k}">{v}</option>' for k, v in TASKS.items()),
        details="".join(detail(row) for row in rows),
    )
    (out / "index.html").write_text(template % data, encoding="utf-8")
    return stats
