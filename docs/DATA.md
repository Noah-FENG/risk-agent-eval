# 数据与工具口径

本项目复用相邻 `credit-strategy-project` 中基于 Home Credit – Credit Risk Model Stability 竞赛数据完成的离线研究。工具只读本地汇总快照，不需要下载比赛数据、运行上游训练或接入数据库。没有客户级字段、真实利润、线上试验结果或个人审批能力。历史样本中只有已获批贷款的表现可见，无法据此推断被拒申请人的表现。

## 快照与引用

| 文件 | 内容 | 示例引用 |
| --- | --- | --- |
| `data/monitoring_weekly.csv` | 2 个模型 × 92 周，每周 1 行 | `weekly:lgbm:64` |
| `data/monitoring_alerts.csv` | 2 个模型 × 7 条规则，含 4 种滞后情景 | `alert:lgbm:ae:26` |
| `data/strategy_key_numbers.csv` | 35 条策略指标，数据行从 1 起计 | `strategy:11` |
| `data/cards.json` | 15 张人工整理的双语证据卡，含来源与适用范围 | `doc:scope` |

证据卡中的 `README.md`、`docs/KEY_NUMBERS.md` 和 `src/monitoring.py` 均指上游项目。`doc:privacy` 则引用当前项目的快照脚本。卡片中的百分比经过舍入。需要计算时优先使用数表中的原始数值。策略表中跨情景的多值结果和前后对照保留为字符串，请按照 `metric` 中的顺序解读。

## 周报与告警

- `scorecard` 为评分卡，`lgbm` 为 LightGBM。周号从 0 起算。第 0–63 周为开发期，第 64–91 周为时间外测试期（OOT）。
- 上游第 06 号笔记本将训练样本排除在表现指标之外。开发期的 `n`、`n_bad`、`gini`、`bad_rate` 和校准指标只看验证样本，共 256,400 笔。OOT 共 244,577 笔。开发期的通过率和分数 PSI 则使用当周全部已评分样本。每个模型评估同一批贷款，两者样本量不可相加。
- `approval_at_cutoff` 为固定分数线下的保留比例，评分卡用 560，LightGBM 用同通过率方案的 555。`approval_shift` 等于当周比例减该模型在验证集的计划比例。比率以小数存储，偏移 −0.02 表示下降 2 个百分点。PSI 以训练样本为基准。
- `ae_ratio` 为实际坏账率除以平均预测 PD。`z` 为校准检验的统计量。它与通过率告警所用的统计量不同。`few_bads` 为真表示坏样本少于 100，单周 Gini 的估计不稳定。
- `first_week` 是从第 64 周开始回放后首次达到连续两周超限要求的周号，连续计数可以跨越第 64 周。`weeks_flagged_before` 统计此前单周超限的周数。空值表示回放期没有触发。
- `known_at_week` 为可观测周。A/E 和 Gini 依赖标签，需加上假定的 13、26（默认）、39 或 52 周滞后。超过第 91 周的时点是推算。其他告警当周可见。直接查询 `weekly` 会看到事后回填的表现数据，不能把它当作当周已知信息。

| 工具规则 | 单周条件 |
| --- | --- |
| `approval` | 通过率绝对偏移至少 2 个百分点且对应的统计量绝对值至少为 2 |
| `missing` | 至少一个特征的缺失率相对训练基准偏移至少 10 个百分点 |
| `ae` | A/E 在 [0.8, 1.25] 之外且校准统计量绝对值至少为 2 |
| `score_psi` | 分数 PSI ≥ 0.10。上游还保留 ≥ 0.25 的另一条规则，当前接口只暴露前者 |
| `feature_psi` | 至少一个特征的 PSI ≥ 0.25 |
| `gini` | 当周 Gini 置信区间上界低于验证集 Gini |

## 调用与复现

```python
from riskagent.tools import call

event = call("alert", {"model": "lgbm", "rule": "ae"})["items"][0]
print(event["first_week"], event["known_at_week"])  # 65 91
print(call("strategy", {"query": "strategy:11"})["items"][0]["value"])  # 884
print(call("search", {"query": "label lag"})["items"][0]["ref"])  # doc:lag
```

`search` 和 `strategy` 支持精确引用。关键词检索采用中文相邻双字、英文词和数字的重合度，对稀有词加权，对原文连续匹配额外加分。返回最多 4 项，无命中时返回空列表。词面重合可能带来无关候选，需核实候选的模型、分组及日期。计算工具支持有限数值的加减乘除，`calc:` 引用记录操作和参数，解释推导时还需注明输入证据。参数越界、未知字段或除零会抛出 `ValueError`。

在本项目根目录执行。只有前两条命令依赖上游项目，默认从 `../credit-strategy-project/data/processed` 读取，也可用 `--source` 指定汇总表目录。

```sh
python scripts/snapshot.py --check
python scripts/snapshot.py
python -m unittest discover -s tests -p test_tools.py
```

第一条只核对源表与已有快照。第二条在校验列名、行数、前两列组合键及顺序后重建三张 UTF-8 CSV。组合键摘要用于发现引用错位，不校验其余字段的业务含义。更新数据时请复核卡片、中文别名和评测期望，重启已缓存数据的进程。最后一条使用便携快照独立测试。
