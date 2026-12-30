PRAGMA foreign_keys=ON;
CREATE TABLE questions (
 id TEXT PRIMARY KEY, batch TEXT NOT NULL, lang TEXT NOT NULL, category TEXT NOT NULL,
 intent_id TEXT NOT NULL, question TEXT NOT NULL, target TEXT NOT NULL, review_key TEXT UNIQUE,
 pilot INTEGER NOT NULL, expected_json TEXT NOT NULL
);
CREATE TABLE model_runs (
 id INTEGER PRIMARY KEY, qid TEXT NOT NULL REFERENCES questions(id), version TEXT NOT NULL,
 route TEXT NOT NULL, status TEXT NOT NULL, answer TEXT NOT NULL, elapsed_ms REAL,
 tokens INTEGER, UNIQUE(qid,version)
);
CREATE TABLE evaluation_results (
 run_id INTEGER PRIMARY KEY REFERENCES model_runs(id), passed INTEGER, semantic INTEGER,
 failures TEXT NOT NULL, refs TEXT NOT NULL
);
CREATE TABLE error_cases (
 run_id INTEGER PRIMARY KEY REFERENCES model_runs(id), kind TEXT NOT NULL, reason TEXT NOT NULL
);
CREATE TABLE annotations (
 qid TEXT REFERENCES questions(id), reviewer TEXT CHECK(reviewer IN ('A','B')),
 passed INTEGER CHECK(passed IN (0,1)), reason TEXT NOT NULL, tag TEXT, seconds REAL,
 PRIMARY KEY(qid,reviewer)
);
CREATE TABLE arbitration (
 qid TEXT PRIMARY KEY REFERENCES questions(id), passed INTEGER CHECK(passed IN (0,1)),
 reason TEXT, tag TEXT, seconds REAL
);
CREATE VIEW scored AS
 SELECT q.id,q.batch,q.lang,q.category,q.intent_id,q.target,r.version,r.status,r.route,
        e.passed,e.semantic,e.failures,x.kind,x.reason,r.elapsed_ms,r.tokens
 FROM questions q JOIN model_runs r ON q.id=r.qid
 JOIN evaluation_results e ON r.id=e.run_id LEFT JOIN error_cases x ON r.id=x.run_id;
CREATE VIEW by_slice AS
 SELECT batch,lang,category,version,count(*) n,sum(passed) passed,
        sum(status='answer' AND passed=0) answered_failed,
        sum(status!='answer' AND target='answer') no_answer,
        sum(semantic IS NOT NULL) semantic_checks,
        round(avg(elapsed_ms),3) mean_ms,sum(tokens) tokens
 FROM scored WHERE batch!='review' GROUP BY batch,lang,category,version;
CREATE VIEW changes AS
 SELECT a.id,a.batch,a.category,a.lang,a.passed old_pass,b.passed new_pass,
 CASE WHEN a.passed=0 AND b.passed=1 THEN 'gain'
      WHEN a.passed=1 AND b.passed=0 THEN 'loss'
      WHEN a.passed=1 AND b.passed=1 THEN 'retained'
      WHEN a.status='answer' AND b.status!='answer' THEN 'failed_to_review'
      ELSE 'unresolved' END change
 FROM scored a JOIN scored b ON a.id=b.id
 WHERE a.version='4.1' AND b.version='4.2' AND a.batch!='review';
CREATE VIEW error_priority AS
 WITH counts AS (
   SELECT version,batch,kind,count(*) n FROM scored WHERE passed=0 GROUP BY version,batch,kind
 )
 SELECT *, dense_rank() OVER (PARTITION BY version,batch ORDER BY n DESC) priority,
        round(100.0*n/sum(n) OVER(PARTITION BY version,batch),1) error_share_pct FROM counts;
-- Collapse the two votes before joining to cases. No per-run counts are multiplied.
CREATE VIEW review_queue AS
 WITH votes AS (
   SELECT qid,max(CASE WHEN reviewer='A' THEN passed END) a,
          max(CASE WHEN reviewer='B' THEN passed END) b
   FROM annotations GROUP BY qid
 )
 SELECT q.id,q.pilot,q.category,q.lang,v.a,v.b,v.a!=v.b disputed,
        CASE WHEN v.a=v.b THEN v.a WHEN v.a!=v.b THEN t.passed END final,
        t.tag arbitration_tag
 FROM questions q LEFT JOIN votes v ON q.id=v.qid LEFT JOIN arbitration t ON t.qid=q.id
 WHERE q.batch='review';
CREATE VIEW reviewer_load AS
 SELECT reviewer,count(passed) completed, count(seconds) timed,
        round(avg(seconds),1) mean_seconds, sum(passed=0) failed
 FROM annotations WHERE passed IS NOT NULL GROUP BY reviewer;
