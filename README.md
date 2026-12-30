# Risk Agent Eval · 信贷风控问答与评测

[V4.2 数据质量看板](reports/v42/index.html) · [使用说明与评审流程](docs/V42.md) · [SQL 分析](v42/queries.sql) · [V4.1 新题评测](reports/v41/index.html) · [V4.0 工作台](reports/v4/index.html) · [English overview](docs/ENGLISH.md) · [项目讲义](docs/LEARN.md) · [运行手册](docs/RUNBOOK.md)

同一批贷款的多周坏账率应该怎样合并？告警出现时，哪些标签已经可见？这个项目用 248 道中英文题检验助手能否选对指标、完成计算并给出可核对的证据。

## V4.2 哪些数字在当时可以回答？

第 70 周回看历史，能查到 LightGBM 的实际坏账率。若要求只使用第 70 周当时掌握的信息，并假定标签滞后 26 周，那么该指标预计第 96 周才可见，系统应说明限制。对没有人群明细的汇总表，不能拿整体数字替代某个地区或客群的结果。

| 同题检查 | V4.1 | V4.2 |
|---|---:|---:|
| 当时不可见，应提示限制 | 0/6 | 6/6 |
| 缺少人群字段，应提示限制 | 3/16 | 16/16 |
| 正常历史与全体查询 | 8/8 | 8/8 |
| 已纳入开发的 24 道复测题 | 17/24 | 20/24 |
| 原始公开数值题 | 154/164 | 154/164 |

另取 V4.1 已通过的 17 个回答，只篡改可见的运算或字段名称。旧评分器检出 0 个，新评分器检出 17 个。以上均为定向检查或回归，不能外推线上表现。真实人工评分尚未收录。

在本地用浏览器打开 `reports/v42/index.html`。Python 3.11+ 标准库即可运行以下命令。导出请指定新的本地目录。

```powershell
python -m v42 ask "LightGBM 第70周的实际坏账率是多少？" --as-of 70 --lag 26
python -m v42 check
python -m v42 export runs/my-first-report
```

[SQLite 表和视图](v42/operations.sql)按不同题组分别比较版本，包含 450 条问题记录和 1,100 条版本或模型运行记录。无人工输入时投票表为空。[评审 A](reports/v42/review-A.html) 与 [评审 B](reports/v42/review-B.html) 支持独立试评、问题分类和停留计时。导入、分歧仲裁及局限见 [V4.2 实验记录](docs/V42.md)。

## V4.1 换一批问法后，助手还可靠吗？

[新题设计与盲评流程](docs/V41.md) · [交互练习](docs/lesson.html)

例如英文的 “between weeks 58 and 61” 需要覆盖连续四周。旧版只查两个端点，即使碰巧答对周号，也缺两周证据。V4.1 对这类区间做完整性检查，并区分未加权、筛选后排序、返回周号与返回指标。

| 评测批次 | V3.6 严格通过 | V4.0 严格通过 | V4.1 严格通过 | V4.1 作答未通过 | V4.1 未作答 |
|---|---:|---:|---:|---:|---:|
| 首轮诊断，已用于 V4.1 修复 | 12/48 | 18/48 | 33/48 | 0 | 15 |
| 锁定 V4.1 后复测 | 4/24 | 4/24 | **17/24** | 3 | 4 |

第二批只有 12 对中英文问题，其中 7 对两种语言都通过。两批均由 AI 辅助设计，有相似意图，保留分批结果。尚未完成真人独立评审。[打开工作台](reports/v41/index.html)可查看三版回答、SQLite 参考查询、证据与未通过项。下载仓库后用浏览器打开 HTML。

```powershell
python -m v41 ask "Which week between weeks 58 and 61 has the highest score PSI for LightGBM?"
python -m v41 check
python -B -m unittest discover -s tests
```

Python 3.11+ 标准库即可。V4.1 使用单独的[查询入口](v41/__init__.py)保留原始版本指纹。[评测代码](scripts/v41/report.py)对照归档预测与现场重放。[评审 A](reports/v41/review-A.html)和[评审 B](reports/v41/review-B.html)可独立完成 12 道试评题或全部 84 道定性题，按[评审说明](docs/V41.md)合并并仲裁。

## V4.0 结果

公开题已参与开发。统一评分后，164 道数值题从 127 道通过提高到 **154 道**，没有原已通过的题退步。84 道定性题另行复核。下载仓库后用浏览器打开 `reports/v4/index.html`，可按题号对照执行计划、来源和失败原因。

| 公开回归题 | V3.6 通过 | V4.0 通过 | V4.0 作答未通过 | V4.0 未作答 |
|---|---:|---:|---:|---:|
| 多步分析 | 11/44 | **36/44** | 3 | 5 |
| 基础数值 | 116/120 | **118/120** | 0 | 2 |

**单独的模型实验**　同一个本地 7B 模型在 50 对中英文诊断题上补充提示示例后，通过数从 11/100 增至 48/100，同时有 29 题给出了错误结果。诊断题由 10 个意图模板生成，不能当作独立新题。默认使用离线规则。详见[实验记录](docs/V4.md)和[机器可读结果](reports/v4/summary.json)。

[定性复核](docs/VALIDATION.md) · [离线盲评](reports/semantic/review.html) · [V3.6 原始实验](docs/MULTISTEP.md) · [V3 中英报告](reports/release/index.html)

## 复现 V4.0

在项目根目录使用 Python 3.11+，只需要标准库。以下命令默认离线运行。

```powershell
python -m riskagent.v4 ask "第10至18周内，评分卡坏样本超过90的周中，坏账率第二高那周的平均预测PD是多少？"
python -m riskagent.v4 check
python -B -m unittest discover -s tests
```

示例从 9 周中筛出 4 周，按实际坏账率排序，读取排名第二的第 14 周的预测违约概率。查看 `plan` 核对筛选条件、排序字段和返回字段，查看 `trace` 核对原始记录。第二条复算公开题和两轮模型存档并核对工作台，第三条运行测试。

V4.0 的 Python 入口为 `from riskagent.v4 import ask`。可从[问题解析](riskagent/v4/compiler.py)、[计划执行](riskagent/v4/plan.py)、[同周比较](riskagent/v4/comparison.py)和[展示一致性检查](riskagent/v4/quality.py)读起。下文保留 V3.6 的命令和架构，`python scripts/multistep.py` 可复现当时结果。

`python -m riskagent check` 仅检查原 164 题。运行 `python scripts/generalization.py` 复算旧版 40 题存档，运行 `python scripts/semantics.py` 核查 84 道定性题的双 AI 评审。

## V3.6 代码从哪里读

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
