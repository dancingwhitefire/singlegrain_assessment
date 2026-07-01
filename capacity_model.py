#!/usr/bin/env python3
"""
Operating artifact for Engineer 004: simple capacity and validation model.

Run:
  python3 capacity_model.py

All numbers are labeled as observed, assumed, or derived.
This is intentionally small enough for a reviewer to inspect quickly.
"""
from dataclasses import dataclass, asdict
from math import ceil
from typing import Dict

SECONDS_PER_DAY = 86_400
DAYS_PER_MONTH = 30
HOURS_PER_MONTH = 730  # ~24 * 365 / 12

@dataclass(frozen=True)
class Inputs:
    events_per_day_observed: int = 50_000_000       # observed from brief
    spike_multiplier_observed: int = 10             # observed from brief requirement
    avg_event_size_bytes_assumed: int = 1_024       # assumption to validate with logs
    live_latency_target_seconds_observed: int = 5   # observed from brief
    current_peak_loss_rate_observed: float = 0.03   # observed from brief
    validation_count_diff_slo_assumed: float = 0.001 # assumed launch SLO = 0.1%
    tenants_observed: int = 500                     # observed from brief ("500+ customers")
    distinct_event_types_assumed: int = 12          # assumed catalog size for aggregate cardinality
    budget_ceiling_usd_month_observed: int = 50_000 # observed from brief infra ceiling


@dataclass(frozen=True)
class CostAssumptions:
    """
    Rough us-east-1 on-demand unit prices, all ASSUMED and to be re-checked
    against the AWS Pricing Calculator before any commitment. The point of this
    block is the reasoning model and the headroom check, not exact billing.
    """
    cloudfront_per_10k_https_req_usd: float = 0.010
    waf_per_million_req_usd: float = 0.60
    kinesis_ingest_per_gb_usd: float = 0.08
    kinesis_retrieval_per_gb_usd: float = 0.04
    kinesis_consumers: int = 2                      # Firehose + Flink
    firehose_per_gb_usd: float = 0.029
    flink_kpu_hour_usd: float = 0.11
    flink_kpu_count_assumed: int = 10               # baseline + autoscale headroom for 10x spike
    redis_node_hour_usd: float = 0.226              # ~cache.r6g.large
    redis_nodes_assumed: int = 2                    # multi-AZ primary + replica
    fargate_task_hour_usd: float = 0.049            # ~1 vCPU + 2 GB
    fargate_avg_tasks_assumed: int = 5              # avg across day incl. spikes
    alb_fixed_usd_month: float = 25.0
    dynamodb_write_per_million_usd: float = 1.25
    dynamodb_read_per_million_usd: float = 0.25
    dynamodb_read_write_ratio_assumed: float = 2.0  # dashboard reads vs aggregate writes
    redshift_rpu_hour_usd: float = 0.36
    redshift_base_rpu_assumed: int = 8
    redshift_active_fraction_assumed: float = 0.5   # serverless only bills while queries run
    s3_per_gb_month_usd: float = 0.023
    s3_retained_tb_assumed: float = 5.0             # raw+curated steady-state footprint
    observability_flat_usd_month: float = 1_000.0   # CloudWatch/alarms/logs, assumed


def derive(i: Inputs) -> Dict[str, float]:
    avg_eps = i.events_per_day_observed / SECONDS_PER_DAY
    spike_eps = avg_eps * i.spike_multiplier_observed
    avg_mb_s = avg_eps * i.avg_event_size_bytes_assumed / 1_000_000
    spike_mb_s = spike_eps * i.avg_event_size_bytes_assumed / 1_000_000
    raw_gb_day = i.events_per_day_observed * i.avg_event_size_bytes_assumed / 1_000_000_000
    raw_tb_month = raw_gb_day * DAYS_PER_MONTH / 1_000

    # Kinesis on-demand removes shard planning, but this rough equivalent helps reviewers reason about scale.
    # Classic Kinesis shard write capacity is commonly reasoned about as ~1 MB/s writes; do not use this as a provisioning command.
    rough_1mbps_write_units_for_spike = ceil(spike_mb_s)

    return {
        "avg_events_per_sec_derived": avg_eps,
        "spike_events_per_sec_derived": spike_eps,
        "avg_ingest_mb_per_sec_derived": avg_mb_s,
        "spike_ingest_mb_per_sec_derived": spike_mb_s,
        "raw_gb_per_day_derived": raw_gb_day,
        "raw_tb_per_30d_month_derived": raw_tb_month,
        "rough_1mbps_write_units_for_spike_derived": rough_1mbps_write_units_for_spike,
    }


def cost_model(i: Inputs, c: CostAssumptions) -> Dict[str, float]:
    """
    Order-of-magnitude monthly cost estimate to test the design against the
    observed $50K/month ceiling. Every unit price is ASSUMED; every output is
    ESTIMATED. This answers "does the baseline plausibly fit?" not "what is the bill?".
    """
    events_month = i.events_per_day_observed * DAYS_PER_MONTH
    requests_month = events_month                                   # assumed 1 request/event
    ingest_gb_month = events_month * i.avg_event_size_bytes_assumed / 1_000_000_000

    cloudfront = requests_month / 10_000 * c.cloudfront_per_10k_https_req_usd
    waf = requests_month / 1_000_000 * c.waf_per_million_req_usd
    kinesis = (ingest_gb_month * c.kinesis_ingest_per_gb_usd
               + ingest_gb_month * c.kinesis_consumers * c.kinesis_retrieval_per_gb_usd)
    firehose = ingest_gb_month * c.firehose_per_gb_usd
    flink = c.flink_kpu_hour_usd * c.flink_kpu_count_assumed * HOURS_PER_MONTH
    redis = c.redis_node_hour_usd * c.redis_nodes_assumed * HOURS_PER_MONTH
    fargate = (c.fargate_task_hour_usd * c.fargate_avg_tasks_assumed * HOURS_PER_MONTH
               + c.alb_fixed_usd_month)

    ddb_writes_month = i.tenants_observed * i.distinct_event_types_assumed * 1_440 * DAYS_PER_MONTH
    ddb_reads_month = ddb_writes_month * c.dynamodb_read_write_ratio_assumed
    dynamodb = (ddb_writes_month / 1_000_000 * c.dynamodb_write_per_million_usd
                + ddb_reads_month / 1_000_000 * c.dynamodb_read_per_million_usd)

    redshift = (c.redshift_rpu_hour_usd * c.redshift_base_rpu_assumed
                * HOURS_PER_MONTH * c.redshift_active_fraction_assumed)
    s3 = c.s3_retained_tb_assumed * 1_000 * c.s3_per_gb_month_usd
    observability = c.observability_flat_usd_month

    line_items = {
        "cloudfront_estimated": cloudfront,
        "waf_estimated": waf,
        "kinesis_on_demand_estimated": kinesis,
        "firehose_estimated": firehose,
        "managed_flink_estimated": flink,
        "elasticache_redis_estimated": redis,
        "fargate_collectors_alb_estimated": fargate,
        "dynamodb_estimated": dynamodb,
        "redshift_serverless_estimated": redshift,
        "s3_storage_estimated": s3,
        "observability_estimated": observability,
    }
    total = sum(line_items.values())
    line_items["TOTAL_monthly_usd_estimated"] = total
    line_items["budget_ceiling_usd_observed"] = float(i.budget_ceiling_usd_month_observed)
    line_items["headroom_multiple_vs_ceiling_derived"] = i.budget_ceiling_usd_month_observed / total
    return line_items


def validation_gates(i: Inputs) -> Dict[str, str]:
    return {
        "durability_gate": "collector returns 2xx only after Kinesis or SQS fallback ack",
        "freshness_gate": f"p95 dashboard freshness <= {i.live_latency_target_seconds_observed}s [observed target]",
        "reconciliation_gate": f"old-vs-new count divergence <= {i.validation_count_diff_slo_assumed:.3%} [assumed SLO] by tenant/event/hour",
        "loss_gate": "accepted_event_count == raw_s3_count after dedupe/replay window",
        "replay_gate": "can rebuild one tenant/day from S3 raw into curated aggregates",
        "gdpr_gate": "delete request creates tombstone and propagates to Redis, DynamoDB, Redshift, curated S3, and export manifests",
    }


def main() -> None:
    inputs = Inputs()
    print("INPUTS")
    for k, v in asdict(inputs).items():
        print(f"  {k}: {v}")

    print("\nDERIVED CAPACITY")
    for k, v in derive(inputs).items():
        if isinstance(v, float):
            print(f"  {k}: {v:,.3f}")
        else:
            print(f"  {k}: {v}")

    print("\nESTIMATED MONTHLY COST (assumed unit prices; verify in AWS Pricing Calculator)")
    costs = cost_model(inputs, CostAssumptions())
    for k, v in costs.items():
        if k == "headroom_multiple_vs_ceiling_derived":
            print(f"  {k}: {v:,.1f}x under ceiling")
        else:
            print(f"  {k}: ${v:,.0f}")

    print("\nVALIDATION GATES")
    for k, v in validation_gates(inputs).items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
