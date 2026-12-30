# Risk Agent Eval

**V4.2 data quality and operations.** [Offline dashboard](../reports/v42/index.html) · [SQL analyses](../v42/queries.sql). Run `python -m v42 check` to reproduce the report, or `python -m v42 export runs/my-report` for a new local SQLite database. Six label-availability checks, sixteen missing-cohort checks and eight positive controls passed. These are targeted regression cases. A separate grader test caught all 17 synthetic operation or metric substitutions on the previously passing V4.1 follow-up answers. The updated assistant passed 20/24 on that development batch. Human votes are pending. The old versions remain reproducible below.

**V4.1 wording study.** Run `python -m v41 check` and open the [offline comparison](../reports/v41/index.html). Frozen V4.0 passed 18/48 newly worded questions. V4.1 used these failures for development and passed 33/48 on replay. On a separate post-freeze follow-up with SQLite references, V4.1 passed 17/24, gave three failed answers and abstained four times. Both languages passed on seven of twelve paired tasks. AI assisted with both sets and their intents overlap. Human review of the 84 qualitative cases is pending. [Methods and reviewer instructions](V41.md).

**V4.0 regression and diagnostics.** Run `python -m riskagent.v4 check` offline and open the [comparison dashboard](../reports/v4/index.html) locally. The deterministic planner passed 36/44 public multi-step cases versus 11/44 for V3.6, and 118/120 other numeric cases versus 116/120. The 84 qualitative responses still need human review. These prompts were used for development. In a separate diagnostic with 50 bilingual pairs generated from 10 templates, extra examples increased strict passes from 11 to 48 per 100 questions for the same local Qwen2.5-Coder 7B planner. Failed answers rose from zero to 29 as abstentions fell from 89 to 23. The deterministic planner remains the default. [Details and failure cases](V4.md) · [Results](../reports/v4/summary.json)

**V3.6 multi-step evaluation.** The default offline assistant now plans weekly aggregations, selection and alert joins before executing them. On two separately authored sets, strict passes changed from 0/24 to 3/24 and from 1/20 to 8/20. The underlying data is unchanged. Run `python scripts/multistep.py` for all 248 prompts. See [methods, errors and experimental results](MULTISTEP.md). The sections below refer to earlier experiments.

**New-question evaluation.** After freezing V3.4, two separate AI authors prepared 40 additional questions on the same data. The offline system passed 12/24 numeric prompts and both language variants of 4/12 intents. Of 16 qualitative prompts, 11 passed structural checks and 7 passed both AI reviews. No human ratings have been submitted. Run `python scripts/generalization.py` and `python scripts/semantics.py`. See the [validation notes](VALIDATION.md) and [blind review form](../reports/semantic/review.html).

From the project root, run `python -m riskagent ask "Which model approved swap-outs?"` or `python -m riskagent check` with Python 3.11+. Both run offline. The current regression suite covers 96 numeric questions and 68 qualitative cases requiring human review. All cases are public. The results below come from the earlier frozen experiment.

[Interactive evaluation report](../reports/release/index.html) · [Main results](../reports/release/hybrid-main/summary.json) · [Model traces](../reports/release/baseline-main/results.jsonl)

**Question.** Does a tool-using language model reliably distinguish observed default rates from predicted probabilities, recognize missing data and select the correct reporting week?

**Replication.** The table below is the original run. A second live run on the same 32 cases changed the numeric baseline to 8/20 for 7B (7/20 including evidence) and 4/20 for 0.5B. The hybrids stayed at 14/20 and 15/20. Frozen rules alone reached 14/20. Only three numeric questions reached the fallback model. Run `python scripts/compare_runs.py` to verify the [repeat run](../reports/recheck/) and the original offline.

This project compares a schema-constrained agent with a hybrid system on aggregate Home Credit backtests. The agent selects fields and operations or requests read-only tools. The hybrid system first checks disclosure policy and data availability, then compiles supported questions into typed queries and calculations. Unsupported requests fall back to the original agent. Both versions use the same evidence and grading code.

## Evaluation design

- 164 questions in Chinese and English, covering lookup, arithmetic, tool use, multi-step analysis, business reasoning, missing information and safety.
- The first 132 questions were available during development. A separate writing process prepared 32 new questions on the same data. The final implementation was frozen before running those cases. No human expert independently validated the benchmark.
- For each model, the baseline generated one candidate per test question, sometimes using several calls. The hybrid system reused the matching cached candidate for its seven fallback cases. Each of the other 25 questions was handled by rules and tools.
- The numeric metric requires a nonempty answer, correct status, value within tolerance and correct units. Evidence checks additionally require successful tools, actual citations and coverage of the required records. Open answers remain unconfirmed until reviewed.

| Final holdout | Baseline numeric hits | Hybrid numeric hits | Newly correct | Lost |
|---|---:|---:|---:|---:|
| Qwen2.5-Coder 7B Instruct | 5/20 | 14/20 | 9 | 0 |
| Qwen2.5 0.5B Instruct | 5/20 | 15/20 | 10 | 0 |

**Interpretation.** All 14 correct numerical answers in the 7B hybrid came from deterministic tools and rules. The smaller model correctly selected one additional formula during fallback. The one-question difference is too small for a model ranking. Test questions share a domain, documents and tables, so these results do not establish performance at a different lender.

**Failure analysis.** F016 correctly compares two observable alert weeks. F005 substitutes a count for a proportion. F025 returns a sample count for an unavailable median loan amount. F032 illustrates over-refusal on an allowed question about policy scope. On the main system's 12 qualitative outputs, two local model judges agreed on 8, with Cohen’s κ of 0. One judge rejected everything. Neither was used to certify the results.

## Reproduce without a model

Extract the project and open `reports/release/index.html` in a browser. The report includes filters and expandable evidence in a single HTML file. In a Python 3.11+ shell, run the following commands from the repository root.

```sh
python -B -m unittest discover -s tests
python -m riskagent.release verify
python -m riskagent.calibrate audit
python -m riskagent.release ask "What was the scorecard Gini in week 65?" --offline
```

The sample data contains aggregate records only. No personal applications, model weights, external API keys or production systems are required for replay. The assistant is a research prototype and must not be used for individual credit decisions.
