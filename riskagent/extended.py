"""Additional numeric operations for queries over the published aggregate tables."""

import re

from . import guarded
from .quant import APPROVAL, BADRATE, LOSS, MODELS, OOT, PP, QUALITATIVE, Query, ordered

# Row numbers are stable evidence IDs from strategy_key_numbers.csv.
RISK_LIMIT = 1
SCORECARD_CUTOFF = 2
LGBM_RISK_CUTOFF = 8
LGBM_MATCHED_CUTOFF = 10
AVOIDED_SHARE = 12
BAD_RATES = {
    4: r"评分卡|scorecard|champion",
    7: r"全批|全部批准|approve[- ]all|all approved",
    14: r"换入|swap[- ]?in\b",
    15: r"换出|swap[- ]?out\b",
}
CI_BOUNDS = {
    "ci_low": r"下限|下界|下沿|lower (?:gini )?(?:confidence|bound|limit|end|ci)",
    "ci_high": r"上限|上界|上沿|upper (?:gini )?(?:confidence|bound|limit|end|ci)",
}
COMPARE = r"差|相隔|比|减去|高几|低几|gap|difference|higher|lower than|minus|subtract"
MATCHED = r"匹配.{0,4}通过率|(?:等|同等|同样|相同|同)(?:通过率|审批率)|通过率(?:相同|一致)|(?:same|matched|matching|equal) approval"
NON_DEFAULT = r"未(?:标记为|标为|被标为)?坏|非坏|未违约|正常贷款|non[- ]?(?:bad|default)|not (?:marked as )?bad|did not default"
COUNT = r"(?<![\d.+\-])(?<!\d,)(\d{1,3}(?:,\d{3})+|\d+)(?![\d.,]\d)"
DEFAULTS = COUNT + r"\s*(?:笔|个|例)?\s*(?:坏账|违约|坏样本|defaults?\b|bad loans?\b)"
TOTAL = (
    COUNT
    + r"\s*(?:笔|个|例)?\s*(?:贷款|样本|申请|loans?\b|observations?\b|applications?\b|records?\b)"
)


def operands(patterns, text):
    """Prefer the comparison clause over the introductory order of model names."""
    for clause in reversed(re.split(r"[,;。?!]", text)):
        if re.search(COMPARE, clause):
            pair = ordered(patterns, clause)
            if len(pair) == 2:
                return pair
    return ordered(patterns, text)


class ExtendedQuery(Query):
    def resolve(self):
        if (
            self.delays
            or self.has(QUALITATIVE)
            or self.has("相对|relative|percent change|基点|basis point")
        ):
            return None
        if self.weeks:
            return self.weekly_comparison()
        if self.has(LOSS) or self.has("预测|forecast|测试集|holdout|test set|out of sample"):
            return None
        return self.sample_rate() or self.strategy_comparison()

    def difference(self, a, b, label, unit):
        if self.has(r"后者减前者|低于|低多少|低几|lower than|less than|subtract .+ from "):
            a, b = b, a
        delta = self.calc("sub", a, b)
        expression = f"{label}: {a:.8g} − {b:.8g}"
        if self.has("绝对|相差|差距|absolute|how far apart|gap between"):
            delta = abs(delta)
            expression = f"|{expression}|"
        return self.answer(expression, delta, unit)

    def insufficient(self, zh, en):
        return dict(
            status="insufficient",
            value=None,
            unit="none",
            refs=self.refs,
            answer=zh if self.zh else en,
        )

    def sample_rate(self):
        if not self.has(r"坏账率|违约率|不良率|(?:bad|default) rate") or self.has(PP):
            return None
        if self.has(r"%|[-+]\s*\d|\d,\d{1,2}(?!\d)") or len(re.findall(COUNT, self.q)) != 2:
            return None
        bad, total = re.findall(DEFAULTS, self.q), re.findall(TOTAL, self.q)
        if len(bad) != 1 or len(total) != 1:
            return None
        num, den = (int(s.replace(",", "")) for s in (bad[0], total[0]))
        if not den or num > den:
            return self.insufficient(
                "样本量必须大于零，违约数不能超过样本量。",
                "Sample size must be positive and at least the default count.",
            )
        return self.answer(f"{num} / {den}", self.calc("div", num, den), "ratio")

    def strategy_comparison(self):
        if self.has(OOT) or not self.has(r"验证|valid(?:ation)?\b"):
            return None
        if self.has(PP):
            return self.swap_gap()
        if self.has(MATCHED) and self.has("减少|少批|避免|avoid|fewer|reduction"):
            if (
                self.has("坏账|坏样本|bad loans?|bads|defaults?")
                and self.has("占比|比例|份额|百分之|百分比|fraction|share|proportion|percentage")
                and not self.has("how many|多少笔|swap|换入|换出")
            ):
                return self.answer(
                    "avoided bads / champion bads", self.strategy(AVOIDED_SHARE), "ratio"
                )
        if (
            len(self.models) == 2
            and self.has(COMPARE)
            and self.has("分数线|门槛|cut[- ]?off|score threshold")
        ):
            return self.cutoff_gap()
        return None

    def cutoff_gap(self):
        matched = self.has(MATCHED)
        percentages = re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*%", self.q)
        targets = [float(x) / 100 for x in percentages] or [
            float(x) for x in re.findall(r"\b0\.\d+\b", self.q)
        ]
        # Comparing at equal volume and comparing at a risk ceiling are separate plans.
        if self.has("通过率差|approval rate difference") or matched == bool(targets):
            return None
        if targets and (len(targets) != 1 or abs(targets[0] - self.strategy(RISK_LIMIT)) > 1e-10):
            return self.insufficient("没有匹配的单一风险上限。", "No single matching risk ceiling.")
        rows = {
            "scorecard": SCORECARD_CUTOFF,
            "lgbm": LGBM_MATCHED_CUTOFF if matched else LGBM_RISK_CUTOFF,
        }
        a, b = (self.strategy(rows[m]) for m in operands(MODELS, self.q))
        return self.difference(a, b, "cutoff", "score")

    def swap_gap(self):
        if not self.has(COMPARE) or not self.has("坏账率|违约率|bad rate|default rate"):
            return None
        rows = operands(BAD_RATES, self.q)
        if len(rows) != 2 or not {14, 15}.intersection(rows):
            return None
        a, b = map(self.strategy, rows)
        return self.difference(a, b, "bad rate", "ratio")

    def weekly_comparison(self):
        if max(self.weeks) > 91 or self.has(
            r"alert|预警|告警|延迟|lag|从第|through|至第|到第|\bto\s+(?:week\s*)?\d"
        ):
            return None
        if len(self.models) == 2 and self.has(r"合并|合计|加总|pooled|combined|sum of"):
            return self.insufficient(
                "两个模型评估同一批贷款，不能合并计数。",
                "Both models score the same loans. Do not pool their counts.",
            )
        if self.multiple_outputs():
            return self.insufficient(
                "一次只能返回一个主值。请分开查询各项指标，或明确指定运算。",
                "Ask for one metric at a time or specify a calculation.",
            )
        if self.has("预测|forecast|predicted|mean_pd"):
            return self.prediction_gap()
        if len(self.weeks) == 1:
            return self.confidence_gap()
        if len(self.weeks) != 2 or len(self.models) != 1:
            return None
        if not self.has(NON_DEFAULT) or not self.has("合并|总共|合计|共计|combined|pooled|total"):
            return None
        if self.has("率|比例|占比|percentage|rate|fraction|share"):
            return None
        rows = [self.get("weekly", model=self.models[0], week=w) for w in self.weeks]
        good = [self.calc("sub", row["n"], row["n_bad"]) for row in rows]
        return self.answer("Σ (n − n_bad)", self.calc("add", *good), "count")

    def multiple_outputs(self):
        """A single value cannot represent a list of metrics or periods."""
        if self.has(r"分别|各自|respectively|separately"):
            return True
        if not self.has(r"和|与|及|、|\band\b") or self.has(COMPARE + r"|变化|change|ratio of"):
            return False
        rates = self.has(APPROVAL) and self.has(BADRATE)
        counts = self.has(r"贷款笔数|样本量|total loans") and self.has(
            r"违约笔数|坏账笔数|defaults"
        )
        return rates or counts

    def prediction_gap(self):
        """For 'A is lower than B by how much', subtract A from B."""
        if len(self.weeks) != 1 or len(self.models) != 1 or not self.has(PP):
            return None
        if not self.has(r"低多少|低几|高多少|高几|lower|higher") or self.has(
            r"减|minus|relative|相对"
        ):
            return None
        fields = ordered(
            {"bad_rate": r"实际|actual|observed", "mean_pd": r"预测|predicted|\bpd\b"}, self.q
        )
        if len(fields) != 2:
            return None
        if self.has(r"低|lower"):
            fields.reverse()
        row = self.get("weekly", model=self.models[0], week=self.weeks[0])
        a, b = fields
        return self.answer(f"{a} − {b}", self.calc("sub", row[a], row[b]), "ratio")

    def confidence_gap(self):
        if not (
            self.has("gini|基尼") and self.has(COMPARE) and self.has(r"置信|confidence|\bci\b")
        ):
            return None
        ends = ordered(CI_BOUNDS, self.q)
        if len(ends) != 1 or self.has(PP) or self.has("width|宽度|percent|%"):
            return None
        models = operands(MODELS, self.q) or self.models
        if not models and self.has("two models|两种模型|两个模型"):
            models = ["scorecard", "lgbm"]
        if len(models) != 2:
            return None
        field = ends[0]
        a, b = (self.get("weekly", model=m, week=self.weeks[0])[field] for m in models)
        return self.difference(a, b, field, "number")


def solve(question, trace):
    query = ExtendedQuery(question)
    result = query.resolve()
    if result is not None:
        trace.extend(query.trace)
    return result


def ask(question, offline=False):
    """Compatibility entry for V3.2."""
    return guarded.ask(question, offline, handlers=(("extended", solve),))


if __name__ == "__main__":
    guarded.run_legacy_cli(ask)
