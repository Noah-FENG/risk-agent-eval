"""Copy validated aggregate tables only. Never read the loan-level source tables."""

import argparse
import csv
import hashlib
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT.parent / "credit-strategy-project" / "data" / "processed"
TABLES = {
    "monitoring_weekly.csv": (
        184,
        "model,week_num,n,n_bad,gini,ci_low,ci_high,few_bads,bad_rate,mean_pd,ae_ratio,z,score_psi,approval_at_cutoff,approval_shift".split(
            ","
        ),
    ),
    "monitoring_alerts.csv": (
        14,
        [
            "",
            "rule",
            "needs_label",
            "first_week",
            "known_at_week",
            "weeks_flagged_before",
            "first_week_from_week_0",
            *[f"known_at_week, lag {n}" for n in (13, 26, 39, 52)],
        ],
    ),
    "strategy_key_numbers.csv": (35, ["section", "metric", "value"]),
}
# Each ordered pair of leading columns identifies an evidence row. A new order
# could silently change strategy:N references and the Chinese metric labels.
KEY_DIGESTS = {
    "monitoring_alerts.csv": "3f7a11f09dfa185a83eb2457fd70e2f3c6d4c5e39a2ca77a578bdf801f885968",
    "monitoring_weekly.csv": "bfea389948a6ab4868ea7e2f127aa2696dfc99c62623c14f2be01d2870862280",
    "strategy_key_numbers.csv": "52f9c066ad46775bea9a35e104246411d9bd64ec2f7a0597b4893535ef7e05ef",
}


def snapshot(source: Path, target: Path, check: bool):
    copied = {}
    for name, (count, cols) in TABLES.items():
        with (source / name).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream)
            fields, rows = next(reader, None), list(reader)
        if fields != cols or len(rows) != count or any(len(row) != len(cols) for row in rows):
            raise ValueError(f"{name}: unexpected shape or header. Review before refreshing.")
        keys = "\n".join("\t".join(r[:2]) for r in rows)
        if hashlib.sha256(keys.encode()).hexdigest() != KEY_DIGESTS[name]:
            raise ValueError(f"{name}: evidence keys or order changed. Review before refreshing.")
        out = io.StringIO()
        csv.writer(out, lineterminator="\n").writerows([fields, *rows])
        copied[name] = out.getvalue()
    for name, text in copied.items():
        if check:
            if (target / name).read_text(encoding="utf-8-sig") != text:
                raise ValueError(f"{name}: snapshot differs from source")
        else:
            target.mkdir(exist_ok=True, parents=True)
            (target / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"{name}: {TABLES[name][0]} rows OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    snapshot(args.source, ROOT / "data", args.check)
