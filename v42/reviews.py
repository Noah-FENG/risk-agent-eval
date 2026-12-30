"""Optional private vote import. Never synthesize reviews or publish free text."""
import json
from pathlib import Path
from scripts.v41 import review
from riskagent.grading import agreement

TAGS = {"correct","scope","evidence","reasoning","reference","ambiguous","other"}


def page(items, slot, keys=None):
    base = review.page(items, slot, keys)
    script = Path(__file__).with_name("timing.js").read_text(encoding="utf8")
    if base.count("</body>") > 0:
        raise ValueError("Check the upstream review template")
    return base.replace("'review-'+version", "'v42-review-'+version").replace(
        "</html>", "<script>\n" + script + "\n</script></html>")


def load(db, items, paths):
    if len(paths) > 3 or len({p.resolve() for p in paths}) != len(paths):
        raise ValueError("Use distinct A, B and optional C exports")
    if not paths:
        return
    ids = dict(db.execute("SELECT review_key,id FROM questions WHERE batch='review'"))
    blobs = {}
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        slot = data["slot"]
        if slot not in ("A","B","C") or slot in blobs:
            raise ValueError("Repeated or invalid reviewer")
        blobs[slot] = data
    if "C" in blobs and not {"A","B"} <= blobs.keys():
        raise ValueError("Need both primary reviews before arbitration")
    for slot, data in sorted(blobs.items()):
        if slot == "C":
            disputes = {r[0] for r in db.execute(
                "SELECT q.review_key FROM questions q JOIN review_queue v ON q.id=v.id WHERE v.disputed=1")}
            if not disputes:
                raise ValueError("No disputes to arbitrate")
        votes = review.validate(data, items, slot, disputes if slot=="C" else None)
        meta = data.get("meta", {})
        if not isinstance(meta,dict) or set(meta)-set(votes):
            raise ValueError("Unexpected annotation metadata")
        for key, vote in votes.items():
            extra = meta.get(key,{})
            if not isinstance(extra,dict):
                raise ValueError("Invalid metadata")
            tag, sec = extra.get("tag"), extra.get("seconds")
            if tag is not None and tag not in TAGS:
                raise ValueError("Unknown review category")
            if sec is not None and (type(sec) not in (float,int) or not 0 <= sec <= 86400):
                raise ValueError("Invalid review duration")
            if vote["passed"] is None and not vote["reason"].strip():
                continue
            record = (vote["passed"],vote["reason"],tag,sec)
            if slot=="C":
                db.execute("INSERT INTO arbitration VALUES(?,?,?,?,?)",(ids[key],*record))
            else:
                db.execute("INSERT INTO annotations VALUES(?,?,?,?,?,?)",(ids[key],slot,*record))


def stats(db):
    if db.execute("SELECT count(*) FROM annotations").fetchone()[0] == 0:
        return None
    rows = list(db.execute("SELECT * FROM review_queue"))
    def paired(pilot):
        return agreement([(bool(r["a"]),bool(r["b"])) for r in rows if (not pilot or r["pilot"])
                          and r["a"] is not None and r["b"] is not None])
    return dict(load=[dict(r) for r in db.execute("SELECT * FROM reviewer_load ORDER BY reviewer")],
                pilot=paired(True), paired=paired(False),
                disputed=sum(r["disputed"]==1 for r in rows),
                pending=sum(r["disputed"]==1 and r["final"] is None for r in rows),
                confirmed_pass=sum(r["final"]==1 for r in rows),
                confirmed_fail=sum(r["final"]==0 for r in rows),
                unresolved=sum(r["final"] is None for r in rows),
                tags=[dict(r) for r in db.execute(
                    "SELECT tag,count(*) n FROM annotations WHERE tag IS NOT NULL GROUP BY tag ORDER BY n DESC,tag")])
