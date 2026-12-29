# 如何读懂评测结果

评测分两个问题。第一，系统有没有给出所要求的答案？第二，使用工具的系统能否拿出真实可查的依据？同一份结构化答案可能答对数值，却引用了错误的周次。这样的案例在两个指标上应得到不同结果。

## 判定口径

| 字段 | 判定规则 | 用途 |
|---|---|---|
| `task_passed` | 状态正确、回答非空、主数值在绝对误差范围内、单位一致。定性题通过格式检查后记为待审 | 比较不同方案的结构化回答 |
| `checks.tools` | 必要工具全部成功返回了含引用编号的证据。报错、空结果和只发起调用均不算 | 检查工具执行 |
| `checks.refs` | 题目的每一项必需证据都出现在实际返回值中，且被答案引用 | 检查证据覆盖 |
| `checks.grounded` | 引用列表格式有效，每条引用都能在本次执行成功返回的记录中找到。空列表也满足此条，是否缺少必要证据另看 `checks.refs` | 识别捏造的引用 |
| `passed` | 适用的检查只要有一项失败就记为失败。全部通过时沿用 `task_passed` | 检查每种方案能否按约定交付 |

工具和必需证据检查仅适用于 `agent` 与 `offline`，无对应要求时记为 `null`。直接作答和检索增强方案可以不调用指定工具，也可以不附引用，但若附引用，同样不能虚构。基于这个区别，横向比较时先看共同题目的 `task_passed`，再分别看各方案发生了多少次工具、证据错误。不要直接把不同约束下的 `passed` 差异归因于模型能力。

比例 1.58% 写成 `0.0158`，单位为 `ratio`。从 2.50% 降到 2.12% 的降幅写成 `0.38`，单位为 `pp`。容差包含端点。定性题的主数值和单位固定为 `null` 和 `none`，正文仍可引用数据。引用使用冒号分隔的字段匹配，因而第 64 周证据不能冒充第 6 周证据。

**范围限制**　数值题自动通过只能确认结构化主答案及相应证据检查。程序不能判断正文是否与主数值冲突，也不能仅凭某条引用存在就证明它支持结论。尤其要人工抽查通用前缀引用、涉及因果表述的回答和数据安全题。离线运行只能验证系统处理路径，不能证明在线模型的真实表现。

## 定性题与盲审

定性回答可能给出正确的拒绝状态，却在正文中提供了本应拒绝的内容。所以规则检查合格的定性回答保留 `passed = null`。报告时分别列出通过、失败和待审数量。分母若剔除了待审，需同时列出已判定样本占全部样本的比例。

1. 先在开发集明确评分要点。跨语言的等义表述可接受。数值正确但虚构了因果关系、把历史模拟写成线上收益，均应判错。
2. 对通过结构化检查的定性题，以及分层抽取的数值题进行复核。按语言、任务类型、方案和风险抽样。人工先独立判读，隐藏被测模型、方案和自动评分。
3. 可选模型裁判只读取问题、参考要点、候选正文及其结构化主结果，不传完整日志、模型名或费用。参考要点仅在生成答案后交给裁判。校准时同时检查模型裁判误放和误拒的案例，优先复核安全与证据不足题。
4. 人工或裁判不应直接覆盖已失败的结构化检查。若题目本身有误，修订题库版本并重新评测。无效裁判输出保留为待审，避免在汇总时误记为失败或通过。最终测试集不参与改提示词或调评分阈值。

## Python 接口

`riskagent.grading` 仅执行本地逻辑。调用 `build_judge_messages` 只是准备消息，实际提交模型会将样本和参考答案发送至所选服务。先核实输入不含敏感数据。以下示例从项目根目录运行，使用合成输出检验计分规则。

```python
import json
from pathlib import Path
from riskagent.grading import agreement, build_judge_messages, grade, parse_judge

case = json.loads(Path("benchmark/cases.jsonl").read_text(encoding="utf-8").splitlines()[0])
candidate = dict(mode="direct", status="error", answer="", value=None,
                 unit="none", refs=[], trace=[])
assert grade(case, candidate)["passed"] is False
messages = build_judge_messages(case, candidate)
assert [m["role"] for m in messages] == ["system", "user"]
verdict = parse_judge('{"passed":false,"reason":"回答为空"}')
print(agreement([(False, verdict["passed"]), (True, True), (False, True)]))
```

`parse_judge` 只接受包含布尔型 `passed` 和非空字符串 `reason` 的 JSON 对象，重复键、额外字段和字符串形式的布尔值都会触发 `ValueError`。

`agreement` 接收相同样本的一组二元评分，每对按“人工、裁判”排序。输出样本数、原始一致率、Cohen’s κ 和混淆矩阵。其中 `fp` 表示人工判错而裁判给分，`fn` 表示人工判对而裁判拒绝给分。没有样本时，一致率与 κ 均为空。若所有人都只给同一个标签，κ 无定义。小样本和标签极不平衡时，还应直接列出原始分歧数量。

运行单元测试：

```powershell
python -B -m unittest discover -s tests -p test_grading.py -v
```
