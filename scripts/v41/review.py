"""Self-contained review assignments. No human labels are generated."""
from hashlib import sha256
import json
from pathlib import Path
from scripts.semantics import review_items
from riskagent.grading import agreement


def digest(text):
    return sha256(text.encode()).hexdigest()


def bundle():
    items = review_items()
    pilot = set()
    for recent in (False, True):
        for status in ("answer", "insufficient", "refuse"):
            pool = [item["key"] for uid, item in items.items()
                    if uid.startswith("S") == recent and item["reference"]["status"] == status]
            if len(pool) < 2:
                raise ValueError("Missing review stratum")
            pilot.update(sorted(pool, key=lambda k: digest("pilot41" + k))[:2])
    return {i["key"]: dict(i, pilot=i["key"] in pilot) for i in items.values()}


def version(items):
    return digest(json.dumps(items, ensure_ascii=False, sort_keys=True))[:20]


def page(items, slot, keys=None):
    selected = [v for k, v in items.items() if keys is None or k in keys]
    selected.sort(key=lambda item: (not item["pilot"], digest(slot+item["key"])))
    payload = dict(version=version(items), slot=slot, items=selected)
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    return Path(__file__).with_name("review.html").read_text(encoding="utf8").replace("__DATA__", data)


def validate(blob, items, slot, keys=None):
    if not isinstance(blob, dict) or blob.get("slot") != slot or blob.get("version") != version(items):
        raise ValueError("Wrong assignment or question version")
    if not isinstance(blob.get("rows"), list):
        raise ValueError("Expected complete list including unreviewed items")
    votes = {}
    for row in blob["rows"]:
        if not isinstance(row, dict) or set(row) != {"key", "passed", "reason"}:
            raise ValueError("Invalid row")
        key, vote, reason = row["key"], row["passed"], row["reason"]
        if not isinstance(key, str) or key in votes or key not in items:
            raise ValueError("Duplicate or unknown item")
        if vote is not None and type(vote) is not bool:
            raise ValueError("Invalid vote")
        if not isinstance(reason, str) or len(reason) > 1200 or (vote is not None and not reason.strip()):
            raise ValueError("Each decision requires a reason of up to 1200 characters")
        votes[key] = row
    if set(votes) != (set(items) if keys is None else set(keys)):
        raise ValueError("Missing or extra rows")
    return votes


def merge(items, first, second, third=None):
    a, b = validate(first, items, "A"), validate(second, items, "B")
    def paired(keys):
        return agreement([(a[k]["passed"], b[k]["passed"]) for k in keys
                          if a[k]["passed"] is not None and b[k]["passed"] is not None])
    paired_keys = {k for k in items if a[k]["passed"] is not None and b[k]["passed"] is not None}
    disputed = {k for k in paired_keys if a[k]["passed"] != b[k]["passed"]}
    arb = validate(third, items, "C", disputed) if third is not None else {}
    final = {k: (arb.get(k, {}).get("passed") if k in disputed else a[k]["passed"])
             if k in paired_keys else None for k in sorted(items)}
    return dict(version=version(items), total=len(items), pilot=paired(k for k in items if items[k]["pilot"]),
                paired=paired(sorted(items)), coverage={s: sum(r["passed"] is not None for r in x.values())
                                                      for s, x in (("A", a), ("B", b))},
                disputes=sorted(disputed), pending_arbitration=sorted(k for k in disputed if final[k] is None),
                confirmed_pass=sum(v is True for v in final.values()),
                confirmed_fail=sum(v is False for v in final.values()),
                unresolved=sum(v is None for v in final.values()), decisions=final)


def run(first, second, output, third=None):
    items = bundle()
    files = [first, second] + ([third] if third else [])
    data = [json.loads(p.read_text(encoding="utf8")) for p in files]
    if len({p.resolve() for p in files}) != len(files):
        raise ValueError("Use independent exports")
    result = merge(items, *data)
    output.mkdir(parents=True, exist_ok=False)
    if result["disputes"] and not third:
        (output / "review-C.html").write_text(page(items, "C", result["disputes"]), encoding="utf8")
    (output / "agreement.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    print(json.dumps({k: v for k, v in result.items() if k != "decisions"}, indent=2))
