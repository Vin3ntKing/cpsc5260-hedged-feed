# One backup for shard 2

With a 750 ms delay, one backup restored all 339 missing top-ten
positions across 95 feeds. With a 20 ms delay the original lists were
already complete. Both settings used the same number of extra RPCs.

## Delayed phases

Each row covers 100 feed requests. Overlap counts the original ten video
IDs that survived. The on-time column counts requests that completed
within 550 ms with at least nine original IDs.

| Primary delay | Policy | Mean overlap | On time, ≥9 | Median | P99 | Candidate RPCs |
|---|---|---:|---:|---:|---:|---:|
| 20 ms | No backup | 10.00 | 100 | 24.4 ms | 25.4 ms | 300 |
| 20 ms | One backup | 10.00 | 100 | 14.2 ms | 15.3 ms | 400 |
| 750 ms | No backup | 6.61 | 10 | 503.5 ms | 505.2 ms | 300 |
| 750 ms | One backup | 10.00 | 100 | 14.8 ms | 15.7 ms | 400 |

With the longer delay, the 339 restored positions involved 285 distinct
video IDs. In 70 feeds the backup restored at least one of the original
top three. In 33 it restored the original first video. For example,
user 10 regained videos 291, 1836 and 1674 at ranks 1, 6 and 9.
Five of the 100 feeds kept all ten IDs even without shard 2.

The replica won all 100 races in each delayed phase. The coordinator
dispatched 100 extra RPCs per 100 requests, a 33.3% increase over the
three-primary baseline. The replica's request counter confirmed all
100 in each case. Across the 400 healthy and recovery requests with
backups enabled, no backup fired and every list matched the full ranking.
All 1,200 feed requests across both policies completed within budget.

At 20 ms the extra traffic bought about 10 ms of median latency savings
without changing the ranking. At 750 ms the same traffic also prevented
the loss of high-ranked videos. These two points do not establish an
optimal trigger or predict behavior under replica contention.

## Method

Two local runs used the same 3,000 videos, seed 5260, and users 1–100.
Each policy ran separately with one coordinator and three primary
processes. The backup arm added one healthy process with the same ID,
seed and data as shard 2. Go 1.23.2 and Python 3.14.7 ran on macOS arm64.

Only primary 2 waited before scoring. In each run, users arrived in
order in three phases with no process restarts. Both policies replayed
the same planned arrival offsets within each phase. Requests were
sequential, spaced 15 ms apart during healthy and recovery phases, 40 ms
apart during the 20 ms injection and 550 ms apart during the 750 ms
injection. Compare the policies within each delay setting. These are
light-load checks with a single seed and no shared slowdown.

The coordinator fired at most one extra request if shard 2 was pending
at 10 ms. This threshold is below the 20 ms injection so both settings
exercise the backup. The first valid list for shard 2 won the race. The
losing call was canceled, and the collection cutoff remained 500 ms.

For this comparison, the client scored completion against a 550 ms
budget, leaving 50 ms beyond the collection cutoff. This budget is an
experiment setting, applied to observed client time. It does not cancel
the client call. The numerator for on-time coverage counts responses
within that budget with at least nine original video IDs. Each phase
issued 100 requests per policy. The runner stops on a failed request or
a ranking mismatch instead of reporting a partial run.

Client time covers the feed request through decoding its response.
Scheduling waits, offline sorting and delay-control calls are excluded.
P99 uses the 99th fastest request out of 100. Timing varies by run,
especially for this small tail sample.

## Reproduce

From the repository root, choose an unused output directory.

```sh
go test -race ./...
python3 compare.py --seed 5260 --users 100 --hedge-ms 10 --cutoff-ms 500 --budget-ms 550 --output replay
```

- [Paired requests](pairs.jsonl) contain one line per delay, phase and
  user. Each arm records the full and served rankings, missing IDs and
  ranks, planned and actual start offsets, elapsed time and backup flags.
  `recovered_ids` lists videos absent from the baseline but restored by
  the backup policy for that user. An ID can count for multiple users.
- [Phase summaries](summary.json) include candidate RPC counts at the
  servers, in order of primaries 0–2 then the replica when enabled.
  `backup_sent` counts coordinator dispatches. Cancellation may still
  consume backend work. RPC counts alone do not measure CPU cost.
- [Original no-backup results](../no-backup/README.md) used sequential
  requests without fixed arrival offsets. The table above uses a fresh
  paired baseline for latency comparisons.
