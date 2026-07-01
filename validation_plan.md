# Validation Plan Artifact

## Goal
Prove the new analytics pipeline preserves accepted events, reaches the <5 second dashboard target, and can be rolled back safely.

## Metrics

| Metric | Source | Gate |
|---|---|---|
| accepted events | collector log counter | baseline for durability |
| Kinesis write success/failure | collector + AWS metrics | no unexplained accepted-write gap |
| SQS fallback depth | SQS metrics | drains to zero after incident |
| raw S3 event count | S3 inventory/query | equals accepted count after replay window |
| Flink lag | Flink metrics | p95 freshness under target |
| dashboard freshness | API synthetic checks | p95 <= 5s [observed target] |
| old-vs-new count diff | reconciliation job | <= 0.1% [assumed SLO] by tenant/event/hour |
| DLQ rate | DLQ metrics | alert on sustained non-zero by reason |

## Reconciliation query sketch

```sql
WITH old_counts AS (
  SELECT tenant_id, event_type, date_trunc('hour', received_at) AS hr, count(*) AS c
  FROM old_pipeline_events
  WHERE received_at >= :start AND received_at < :end
  GROUP BY 1,2,3
),
new_counts AS (
  SELECT tenant_id, event_type, date_trunc('hour', received_at) AS hr, count(DISTINCT event_id) AS c
  FROM new_curated_events
  WHERE received_at >= :start AND received_at < :end
  GROUP BY 1,2,3
)
SELECT
  coalesce(o.tenant_id, n.tenant_id) AS tenant_id,
  coalesce(o.event_type, n.event_type) AS event_type,
  coalesce(o.hr, n.hr) AS hr,
  o.c AS old_count,
  n.c AS new_count,
  abs(coalesce(n.c,0) - coalesce(o.c,0)) / greatest(coalesce(o.c,0), 1)::float AS diff_rate
FROM old_counts o
FULL OUTER JOIN new_counts n USING (tenant_id, event_type, hr)
ORDER BY diff_rate DESC;
```

## Synthetic canary

Every 60 seconds [assumed validation interval], send a known event for a test tenant. Assert:

1. collector returns success;
2. event appears in raw S3/Kinesis-derived audit path;
3. event updates DynamoDB recent aggregate;
4. dashboard API shows it within 5 seconds [observed target];
5. replaying the event does not double count because `event_id` is idempotent.

## Rollback test

Before customer cutover, run a game day:

1. disable Flink sink for 10 minutes [assumed test duration];
2. verify collectors continue committing to Kinesis/S3 or SQS fallback;
3. switch dashboard API to old pipeline by feature flag;
4. restore Flink and replay missing range;
5. compare counts and freshness before re-enabling new read path.
