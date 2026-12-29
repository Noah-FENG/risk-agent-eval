# Risk Agent Eval · 信贷风控问答与评测

[中英实验报告](reports/release/index.html) · [English overview](docs/ENGLISH.md) · [交互练习](docs/lesson.html) · [项目讲义](docs/LEARN.md) · [运行手册](docs/RUNBOOK.md)

同一批贷款的多周坏账率应该怎样合并？告警出现时，哪些标签已经可见？这个项目用 248 道中英文题检验助手能否选对指标、完成计算并给出可核对的证据。

**最新验证**　[多步分析与独立测试](docs/MULTISTEP.md) · [语义复核](docs/VALIDATION.md) · [离线盲评页](reports/semantic/review.html) · [模型选择](docs/AUDIT.md)

V3.6 将周报分析拆成查询计划和计算执行。新增两批共 44 道多步题，同题对照中旧版通过 1 道，当前版通过 11 道。另有 204 道已公开的回归题。结果用于研究与错例分析，尚无真人评分。上方中英交互报告展示更早的 V3 实验。

## 先跑一次

在项目根目录使用 Python 3.11+，只需要标准库。以下命令默认离线运行。

```powershell
python -m riskagent ask "第20至30周内，评分卡坏账率最高的那周，平均预测违约率是多少？"
python scripts/multistep.py
```

第一条先按坏账率选周，再读取预测违约概率。查看 `plan` 可核对选择条件与目标字段，查看 `trace` 可核对原始记录。第二条离线回放所有题目，分批汇总新旧版本的数值结果。

`python -m riskagent check` 仅检查原 164 题。运行 `python scripts/generalization.py` 复算旧版 40 题存档，运行 `python scripts/semantics.py` 核查 84 道定性题的双 AI 评审。

## 代码从哪里读

| 任务 | 对应代码 |
|---|---|
| 接收问题 | [命令行](riskagent/__main__.py) 与 Python 的 [`from riskagent import ask`](riskagent/__init__.py) 使用相同入口 |
| 检查请求 | [调度](riskagent/guarded.py) 先调用[请求检查](riskagent/preflight.py)，处理个人信息、授信权限和数据范围 |
| 多步周报分析 | [解析器](riskagent/planner.py) 确定指标、时段、运算和单位，[执行器](riskagent/series.py) 查表、筛选与计算 |
| 查证与计算 | [概念解释](riskagent/explain.py) 查证据卡，[扩展计算](riskagent/extended.py) 处理组合指标，剩余问题交给[原有规则](riskagent/release.py) |
| 复核结果 | [工具](riskagent/tools.py) 返回记录，[评分器](riskagent/grading.py) 核对状态、数值、单位、工具与引用 |

规则未命中时，默认提示需要复核。配置模型服务后，可用 `ask --online` 允许回退到[字段选择](riskagent/typed.py)与[多轮工具调用](riskagent/agent.py)。模型基线、断点续跑及盲审见[运行手册](docs/RUNBOOK.md)。

## 早期 V3 实验中模型和规则各贡献了多少

V3 用前 132 题开发，冻结实现后在最后 32 题上配对回放。工具基线已包含字段筛选、模型选运算和程序计算。混合方案先尝试领域规则，剩余问题复用同题、同模型的基线输出。

| 同一批 20 道数值题 | 首次实验 | 重新推理或复算 |
|---|---:|---:|
| 只用冻结版规则 | 未单列 | **14/20** |
| Qwen2.5-Coder 7B 基线 → 混合 | 5 → 14 | 8 → 14 |
| Qwen2.5 0.5B 基线 → 混合 | 5 → 15 | 4 → 15 |

32 题中规则覆盖 25 题，仅 3 道数值题需要模型回退。**7B 的 14 次命中全部来自规则**。0.5B 只在 F019 多答对一道，样本量不足以给两个模型排名。复测中 7B 基线的 8 道命中有 1 道引用不全。两次使用同一批问题，不能合并计算样本量。

运行 `python scripts/compare_runs.py` 可离线核对两轮记录和纯规则对照。需要人工复核当前回答时，用 `python -m riskagent check --review-dir runs/review` 在新目录生成盲审表。

打开[离线报告](reports/release/index.html)，搜索 F016 看标签延迟怎样影响告警，再搜索 F025 查看缺失数据导致的误答。也可运行 `python scripts/walkthrough.py F016 F025` 逐步查看。

## 深入阅读

- [数据口径](docs/DATA.md) · [评分规则](docs/GRADING.md) · [实验复盘](docs/RESULTS.md)
- [V1 基线](V1.md) · [V2 首轮留出](docs/HOLDOUT.md) · [V3 最终留出](docs/FINAL.md)
- [请求边界](docs/GUARDRAILS.md) · [数值扩展](docs/EXTENDED.md) · [7B 错例](reports/audit/main.md) · [小模型错例](reports/audit/small.md)

数据只包含历史已获批贷款的汇总统计。题库由 AI 辅助编写，未经信贷专家独立标注。项目用于研究与教学，不能据此决定个人授信。
