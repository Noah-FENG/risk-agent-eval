-- 1. Compare task outcomes, keeping each batch and language separate.
SELECT batch, lang, version, sum(n) AS n, sum(passed) AS passed,
       round(100.0 * sum(passed) / sum(n),1) AS pass_pct,
       sum(answered_failed) AS answered_failed, sum(no_answer) AS no_answer
FROM by_slice GROUP BY batch,lang,version ORDER BY batch,lang,version;

-- 2. A paired gain requires both language variants to pass on the same intent.
WITH paired AS (
 SELECT batch,version,intent_id,min(passed) both_pass,max(passed) either_pass
 FROM scored WHERE batch IN ('templates','diagnostic','followup')
 GROUP BY batch,version,intent_id HAVING count(DISTINCT lang)=2
)
SELECT batch,version,count(*) pairs,sum(both_pass) both_pass,
       sum(either_pass-both_pass) one_pass
FROM paired GROUP BY batch,version ORDER BY batch,version;

-- 3. Identify regressions and shifts to manual work without double-counting votes.
SELECT batch, change, count(*) n, group_concat(id, ', ') cases
FROM changes WHERE change!='retained' GROUP BY batch,change ORDER BY batch,change;

-- 4. Prioritize the most frequent failing checks, retaining ties.
SELECT * FROM error_priority WHERE priority<=2 ORDER BY batch,version,priority,kind;

-- 5. Archived LLM prompt experiments. The SQL never estimates money from tokens.
WITH costs AS (
 SELECT version,count(*) calls,sum(tokens) token_count,round(avg(elapsed_ms),1) mean_ms,
        sum(passed) passes FROM scored WHERE tokens IS NOT NULL GROUP BY version
)
SELECT *,round(1.0*token_count/nullif(passes,0),1) tokens_per_pass FROM costs;

-- 6. Time spent per rated item and distribution of issue tags.
SELECT * FROM reviewer_load;
SELECT reviewer,tag,count(*) n,round(avg(seconds),1) mean_seconds FROM annotations
WHERE passed IS NOT NULL GROUP BY reviewer,tag ORDER BY reviewer,n DESC;

-- 7. Paired coverage, human agreement and open disputes. Nulls are not failures.
SELECT pilot,count(*) total,count(disputed) paired,
       round(avg(1.0-disputed),3) agreement,
       sum(disputed) disagreements, sum(disputed=1 AND final IS NULL) pending,
       count(final) resolved
FROM review_queue GROUP BY pilot;

-- 8. Inspect disagreements locally, after both reviews are locked.
SELECT q.id,q.question,a.tag issue_a,b.tag issue_b,a.reason reason_a,b.reason reason_b,
       v.final,v.arbitration_tag
FROM review_queue v JOIN questions q ON v.id=q.id
JOIN annotations a ON q.id=a.qid AND a.reviewer='A'
JOIN annotations b ON q.id=b.qid AND b.reviewer='B'
WHERE v.disputed=1 ORDER BY q.id;
