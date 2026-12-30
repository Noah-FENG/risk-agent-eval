"""Run a new batch without labels. Always score the saved predictions, never rerun."""
import json
import hashlib
import unicodedata

from ..pipeline import ROOT, read_rows
from .replay import FILES, OUT, baseline, ask, assess, snapshot, pairs


def normalized(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def frozen():
    release = json.loads((OUT / "summary.json").read_text(encoding="utf8"))["snapshot"]
    if release != snapshot():
        raise ValueError("Code or data changed since the report was generated")
    return hashlib.sha256(json.dumps(release, sort_keys=True).encode()).hexdigest()


def predict(source, output):
    version = frozen()
    seen = {normalized(c["question"]) for name in FILES
            for c in read_rows(ROOT / f"benchmark/{name}.jsonl")}
    seen.update(normalized(c["question"]) for c in pairs())
    results = {}
    for item in read_rows(source):
        if set(item) != {"id", "question"} or not all(isinstance(x, str) and x.strip() for x in item.values()):
            raise ValueError("Unlabeled input must have only string id and question")
        uid, text = item["id"], item["question"]
        key = normalized(text)
        if not key or key in seen or uid in results:
            raise ValueError(f"Duplicate, empty or known prompt / ID: {uid}")
        seen.add(key)
        results[uid] = dict(question=text, old=baseline(text), new=ask(text))
    if not results:
        raise ValueError("Empty input")
    with output.open("x", encoding="utf8") as handle:
        json.dump(dict(snapshot=version, results=results), handle, ensure_ascii=False, allow_nan=False)


def score(saved, labels):
    batch = json.loads(saved.read_text(encoding="utf8"))
    if batch["snapshot"] != frozen():
        raise ValueError("Prediction snapshot mismatch")
    cases = read_rows(labels)
    results = batch["results"]
    if len(cases) != len(results) or {r["id"] for r in cases} != set(results):
        raise ValueError("Label IDs must match predictions exactly")
    rows = []
    for case in cases:
        uid = case["id"]
        if case["question"] != results[uid]["question"]:
            raise ValueError("Question changed")
        rows.append(dict(id=uid, **{arm: assess(case, results[uid][arm]) for arm in ("old", "new")}))
    return dict(n=len(rows), numeric=sum(c["expected"]["value"] is not None for c in cases),
                **{arm: sum(r[arm]["passed"] is True for r in rows) for arm in ("old", "new")},
                rows=rows)
