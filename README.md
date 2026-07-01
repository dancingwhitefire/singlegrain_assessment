# Engineer 004 Operating Artifact

This artifact accompanies `submission.md`. Its purpose is not to prove an exact
AWS bill, but to show the reasoning model, the labeled assumptions, and the
validation gates that would be used before production cutover.

## Files

- `capacity_model.py` — derives event/sec, spike throughput, raw GB/day, a
  line-item monthly cost estimate vs. the $50K ceiling, and validation gates
  from labeled inputs.
- `capacity_model_output.txt` — captured output of the script for reviewers who
  do not run it. Regenerate with `python3 capacity_model.py > capacity_model_output.txt`.
- `validation_plan.md` — old-vs-new reconciliation, synthetic canary, and
  rollback test plan.
- `sample_events.jsonl` — example canonical event contract.

## Run

```bash
python3 capacity_model.py
```

No dependencies beyond the Python 3 standard library.

## Headline results (from the captured output)

| Metric | Value | Label |
|---|---:|---|
| Average throughput | ~579 events/sec | derived |
| 10x spike throughput | ~5,787 events/sec | derived |
| Raw ingest | ~51 GB/day | derived |
| Estimated infra cost | ~$6.6K/month | estimated |
| Headroom vs. $50K cap | ~7.5x | derived |

## How to read the numbers

Every input is tagged `observed` (from the brief), `assumed` (to be validated),
or `derived`/`estimated` (computed). The cost model uses **assumed us-east-1
unit prices** and answers "does the baseline plausibly fit under $50K?" — not
"what is the exact bill?" Re-check unit prices in the AWS Pricing Calculator
before any commitment. Swapping the assumptions in `CostAssumptions` /
`Inputs` re-derives every downstream number.
