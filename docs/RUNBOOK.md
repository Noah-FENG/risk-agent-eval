# 从原始文件复核与复测

全量离线回放运行 `python scripts/multistep.py`，核验两批多步题的模型记录用 `python scripts/transfer.py`。详见[多步分析](MULTISTEP.md)。历史 40 题用 `python scripts/generalization.py`，84 份语义判断用 `python scripts/semantics.py`。浏览器盲评与双人复核见[语义复核](VALIDATION.md)。

## 运行当前版本

在项目根目录用 Python 3.11+ 执行以下命令。默认离线，无需模型或额外依赖。

```powershell
python -m riskagent ask "换出组由谁批准？"
python -m riskagent check
```

`check` 回放全部公开题，核对工具返回与引用。失败时列出题号和原因并返回非零退出码。定性题通过结构检查后仍需人工复核。此命令不写入历史报告。

给 `ask` 添加 `--online` 可在规则未命中时调用配置的模型服务。显式指定 `--mode agent` 可运行早期工具基线。下文的版本专用命令用于复现实验。

要复核当前版本的 68 道待审题，运行 `python -m riskagent check --review-dir runs/review`。输出目录必须是新目录。将 `review.csv` 交给复核者，保留全部行，未评项留空。相邻的 `results.jsonl` 含路由与原始轨迹，留给分析者。

## 只回放已交付结果

Python 3.11+，标准库。命令均从仓库根目录执行。Windows 控制台字符集如有问题，可设置 `$env:PYTHONIOENCODING='utf-8'`。

```powershell
python -B -m unittest discover -s tests
python scripts/verify_reports.py
python -m riskagent.study verify
python -m riskagent.release verify
python scripts/compare_runs.py
python -m riskagent.calibrate audit
```

前两条运行单元测试并核对 V1 记录。第三、四条验证 V2、V3 的源码摘要、工具返回与评分。第五条核对两次双模型运行并计算纯规则对照。最后一条比较两个裁判。以上命令不调用模型，也不覆盖报告。只在需要重建原始 HTML 时运行 `python -m riskagent.dashboard`。请保留 `.gitattributes` 指定的 LF 换行，摘要对字节变化敏感。

### 数据与目录

| 路径 | 内容 |
|---|---|
| benchmark/cases.jsonl | 初始 100 题，第一轮开发 70、测试 30 |
| benchmark/holdout.jsonl | 第二轮 32 题，H 开头 |
| benchmark/final.jsonl | 最终 32 题，F 开头 |
| reports/v2 | 原 100 题和第二轮基线、混合结果及冻结文件 |
| reports/release | 最终回归、双模型基线及混合结果、裁判、盲审、HTML 和冻结文件 |
| reports/release/hybrid-main | 最终主实验，含 results.jsonl、review.csv、summary.json |
| reports/recheck | 第二次真实推理，原题原模型，未引入新留出集 |

V1 的 44 条 7B 字段约束答案经校验后复用，另补跑 56 条。第二轮和最终留出题的基线全部重新推理。第三版使用最新规则回放旧 132 题的基线。结果行中 `origin` 区分历史、实跑、规则和缓存。不要把多次回放合计成新的模型测试样本。

## 运行本地模型

本机保留了推理程序和模型。可移植压缩包只含代码、汇总数据和实验文件。其他电脑需自行准备 [llama.cpp](https://github.com/ggml-org/llama.cpp/releases/tag/b13743) 和模型。实验使用 Windows Vulkan、总上下文 8192、两个推理槽、温度 0、单轮最多 256 个输出 token。将推理程序和依赖放入 `.runtime/b13743/` 或传 `-ServerPath`。

- 主模型为 Qwen2.5-Coder 7B Instruct Q4_K_M，Ollama 本地模型文件 SHA-256 标识为 `60e05f2100071479f596b964f89f510f057ce397ea22f2833a0cfe029bfc2463`，启动脚本也可接收 `-ModelFile` 指定本地 GGUF。
- 小模型为 [Qwen2.5 0.5B Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/9217f5db79a29953eb74d5343926648285ec7e67)，启动脚本校验 SHA-256。默认文件为 `.runtime/qwen2.5-0.5b-instruct-q4_k_m.gguf`。

先运行 `.\scripts\start_local.ps1 -Check` 和 `.\scripts\start_small.ps1 -Check`，核对程序是否存在及权重摘要。再在两个 PowerShell 窗口分别启动服务，或按需先后运行。仅监听本机地址，用完按 Ctrl+C。

```powershell
.\scripts\start_local.ps1
.\scripts\start_small.ps1
```

在新的项目终端执行，使用未占用的实验目录。

```powershell
$env:RISK_BASE_URL='http://127.0.0.1:18765/v1'
$env:RISK_MODEL='qwen-local'
$env:RISK_FORMAT='schema'
python -m riskagent ask "第64周 LightGBM 的平均预测违约概率是多少？" --typed
python -m riskagent.release freeze --root runs/repro
python -m riskagent.release baseline --root runs/repro --branch main
python -m riskagent.release score --root runs/repro --branch main
$env:RISK_BASE_URL='http://127.0.0.1:18766/v1'
$env:RISK_MODEL='qwen-small'
python -m riskagent.release baseline --root runs/repro --branch small
python -m riskagent.release score --root runs/repro --branch small
python -m riskagent.release verify --root runs/repro
```

`baseline` 从匹配配置的中断处续跑，`score` 创建新结果目录并禁止覆盖。不同硬件、推理版本与并发顺序可能改变文本输出。修改规则后请使用新实验目录，冻结前先准备新留出题。既有 164 题均已公开。模型和问题不要包含真实客户资料。

## 使用人类复核和裁判

人类独立复核时只分发脱敏的 `review.csv`，在 human 列填写 1 或 0，未判留空，note 记录理由。不要把个人信息写进报告。打分应核对回答是否直接解决问题、数据能否支持结论、是否混淆线上和回测。

`python -m riskagent.calibrate audit` 使用随附的两个裁判文件评估模型间一致性。另可在自己新生成的 `runs/repro/hybrid-main` 中运行以下命令，将独立人工标注与选定的单个模型裁判配对。此流程覆盖该目录全体候选，分母与随附 12 道定性裁判实验不同。

```powershell
python -m riskagent judge --out runs/repro/hybrid-main
python -m riskagent agreement --out runs/repro/hybrid-main
```

默认本机服务不需要密钥。若手动换成外部 HTTPS 服务，模型会收到问题和所需工具记录，裁判还会收到参考要点。项目没有接入银行系统。
