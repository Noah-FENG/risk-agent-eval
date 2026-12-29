"""Build a portable HTML report. All variable data is text, never executable HTML."""

import json
from pathlib import Path

from .calibrate import audit, items
from .release import DEST, compare, freeze, read_rows


def build():
    freeze(DEST)
    data = {"judges": audit()}
    mapping = {k: r["case"]["id"] for k, r in items().items()}
    for branch in ("main", "small"):
        compare(DEST, branch, True)
        stats = json.loads((DEST / f"hybrid-{branch}/summary.json").read_text(encoding="utf8"))
        votes = {mapping[r["review_id"]]: r for r in read_rows(DEST / f"judge-{branch}.jsonl")}
        data[branch] = dict(stats=stats, votes=votes)
        for variant in ("baseline", "hybrid"):
            data[branch][variant] = read_rows(DEST / f"{variant}-{branch}/results.jsonl")
    template = Path(__file__).with_name("release.html").read_text(encoding="utf8")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    html = template.replace("/*DATA*/", payload.replace("<", r"\u003c"))
    (DEST / "index.html").write_text(html, encoding="utf8")


if __name__ == "__main__":
    build()
