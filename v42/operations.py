"""Build an offline SQLite warehouse from paired runs and optional private exports."""
import json
from pathlib import Path
import sqlite3
from time import perf_counter

from riskagent.pipeline import ROOT, read_rows
from riskagent.v4.replay import FILES, pairs
from riskagent.v4.quality import grade as legacy_grade
from riskagent.v4 import ask as model_plan
from scripts.semantics import blind_item
from scripts.v41 import review
from v41 import ask as old
from . import ask
from . import reviews
from .quality import grade
from .probes import probe_cases, mutate

HERE = Path(__file__).parent
OUT = ROOT / "reports/v42"


def batches():
    for name in FILES:
        for case in read_rows(ROOT/f"benchmark/{name}.jsonl"):
            yield ("review" if case["expected"]["value"] is None else "public"), case
    for case in pairs():
        yield "templates",case
    for batch, path in [("diagnostic","labels"),("followup","followup")]:
        for case in read_rows(ROOT/f"reports/v41/{path}.jsonl"):
            yield batch,case
    for case in probe_cases():
        yield "guards",case


def record(db,batch,c,version,r,elapsed,tokens=None):
    score = grade(c,r)
    ok = score["passed"]
    failed = [k for k,v in score["checks"].items() if v is False]
    if batch=="guards" and c["expected"]["status"]=="insufficient":
        # These tests check the boundary, not the quality of the explanatory text.
        ok = not failed and not any(t["tool"]=="weekly" for t in r["trace"])
        if not ok and not failed:
            failed.append("unexpected_data_access")
    rid = db.execute("INSERT INTO model_runs(qid,version,route,status,answer,elapsed_ms,tokens) VALUES(?,?,?,?,?,?,?)",
                     (c["id"],version,r["route"],r["status"],r["answer"],elapsed,tokens)).lastrowid
    db.execute("INSERT INTO evaluation_results VALUES(?,?,?,?,?)",
               (rid,ok,score["checks"]["semantic"],",".join(failed),json.dumps(r["refs"])))
    if ok is False:
        if batch=="guards":
            kind=c["category"]
        elif batch=="review":
            kind="structure"
        elif r["status"]!="answer":
            kind="no_answer"
        else:
            kind=next((x for x in ("semantic","plan_label","display","unit","value","refs","tools") if x in failed),"other")
        db.execute("INSERT INTO error_cases VALUES(?,?,?)",
                   (rid,kind,r.get("reason") or r.get("guard_reason") or ",".join(failed)))
    return ok


def populate(db,items,paths):
    db.row_factory=sqlite3.Row
    db.executescript((HERE/"operations.sql").read_text(encoding="utf8"))
    archive={arm:{r["question"]:r for r in read_rows(ROOT/f"reports/v4/{arm}.jsonl")}
             for arm in ("base","guided")}
    mutations={v:dict(n=0,old_caught=0,new_caught=0) for v in ("4.1","4.2")}
    for batch,c in batches():
        q=c["question"]
        key=None
        pilot=False
        if batch=="review":
            item=blind_item(c,ask(q))
            key=item["key"]
            pilot=items[key]["pilot"]
            if dict(item,pilot=pilot)!=items[key]:
                raise ValueError("Existing review inputs changed")
        pair_id=c["id"].rsplit("-",1)[0] if batch in ("templates","followup","diagnostic") else c["id"]
        db.execute("INSERT INTO questions VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (c["id"],batch,c["lang"],c["category"],pair_id,q,c["expected"]["status"],key,pilot,
                    json.dumps(c["expected"],ensure_ascii=False)))
        for version,fn in (("4.1",old),("4.2",ask)):
            start=perf_counter()
            row=fn(q)
            elapsed=(perf_counter()-start)*1000
            ok=record(db,batch,c,version,row,elapsed)
            if batch=="followup" and ok:
                changed=mutate(row)
                stats=mutations[version]
                stats["n"]+=1
                stats["old_caught"]+=legacy_grade(c,changed)["passed"] is False
                stats["new_caught"]+=grade(c,changed)["passed"] is False
        if batch=="templates":
            for arm,records in archive.items():
                saved=records[q]
                record(db,batch,c,arm,model_plan(q,candidate=saved["raw"]),
                       saved["seconds"]*1000,saved["usage"]["total_tokens"])
    reviews.load(db,items,paths)
    db.commit()
    return mutations


def summary(db,mutations):
    def query(sql):
        return [dict(r) for r in db.execute(sql)]
    return dict(
        totals=query("""SELECT batch,version,count(*) n,sum(passed) passed,
                sum(passed=0 AND status='answer') answered_failed,
                sum(status!='answer' AND target='answer') no_answer,
                sum(semantic IS NOT NULL) semantic_checks,sum(tokens) tokens
                FROM scored WHERE batch!='review' GROUP BY batch,version ORDER BY batch,version"""),
        changes=query("""SELECT batch,change,count(*) n FROM changes GROUP BY batch,change ORDER BY batch,change"""),
        errors=query("SELECT * FROM error_priority ORDER BY version,batch,priority,kind"),
        guards=query("""SELECT category,version,count(*) n,sum(passed) passed FROM scored WHERE batch='guards'
                      GROUP BY category,version ORDER BY category,version"""),
        models=query("""SELECT version, sum(tokens) tokens,round(avg(elapsed_ms),1) mean_ms,count(*) n
                        FROM scored WHERE version IN ('base','guided') GROUP BY version ORDER BY version"""),
        review_n=db.execute("SELECT count(*) FROM review_queue").fetchone()[0],
        mutations=mutations,human=reviews.stats(db))


def files(db,items,stats):
    rows=[dict(r) for r in db.execute("""
    SELECT c.*,q.question,a.answer before,b.answer after,x.reason,y.failures,y.semantic
    FROM changes c JOIN questions q ON c.id=q.id
    JOIN model_runs a ON q.id=a.qid AND a.version='4.1'
    JOIN model_runs b ON q.id=b.qid AND b.version='4.2'
    JOIN evaluation_results y ON b.id=y.run_id LEFT JOIN error_cases x ON x.run_id=b.id
    ORDER BY c.id""")]
    payload=json.dumps(dict(stats=stats,rows=rows),ensure_ascii=False,separators=(",",":"),allow_nan=False)
    template=(HERE/"dashboard.html").read_text(encoding="utf8")
    pages={"summary.json":json.dumps(stats,ensure_ascii=False,indent=2)+"\n",
           "index.html":template.replace("__DATA__",payload.replace("<",r"\u003c"))}
    for slot in ("A","B"):
        pages[f"review-{slot}.html"]=reviews.page(items,slot)
    conflicts=[r[0] for r in db.execute("""SELECT q.review_key FROM review_queue v
                  JOIN questions q ON q.id=v.id WHERE v.disputed=1""")]
    if conflicts and stats["human"]["pending"]:
        pages["review-C.html"]=reviews.page(items,"C",conflicts)
    return pages


def run(command,folder=None,paths=()):
    if command!="export" and paths:
        raise ValueError("Private votes belong in export only")
    if command=="export":
        folder=folder.resolve()
        if not folder.is_relative_to((ROOT/"runs").resolve()):
            raise ValueError("Keep private exports under runs/")
        folder.mkdir(parents=True,exist_ok=False)
    else:
        folder=OUT
        if command=="build":
            folder.mkdir(exist_ok=True,parents=True)
    db=sqlite3.connect(folder/"operations.sqlite" if command=="export" else ":memory:")
    try:
        items=review.bundle()
        stats=summary(db,populate(db,items,paths))
        for name,body in files(db,items,stats).items():
            target=folder/name
            if command=="check":
                if target.read_text(encoding="utf8")!=body:
                    raise ValueError(f"Stale V4.2 artifact: {name}")
            else:
                target.write_text(body,encoding="utf8",newline="\n")
        for part in stats["totals"]:
            print(part["batch"],part["version"],part["passed"],"/",part["n"])
        print("mutations",stats["mutations"],"human",stats["human"])
    finally:
        db.close()
