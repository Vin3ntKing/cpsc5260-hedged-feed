# When both copies of shard 2 are slow

The replica received 200 extra candidate requests across the two delayed
phases. It won zero races. All 200 feeds returned the same ten videos in
the same order as their paired no-backup requests.

## Delayed phases

Each row represents 100 feeds. Overlap is the mean number of original
top-ten IDs retained. The on-time column counts feeds that kept at least
nine IDs and finished within 550 ms.

| Delay per copy | Policy | Mean overlap | On time, ≥9 | Median | P99 | Candidate RPCs |
|---|---|---:|---:|---:|---:|---:|
| 20 ms | No backup | 10.00 | 100 | 24.44 ms | 25.86 ms | 300 |
| 20 ms | One backup | 10.00 | 100 | 23.98 ms | 25.50 ms | 400 |
| 750 ms | No backup | 6.61 | 10 | 503.32 ms | 504.02 ms | 300 |
| 750 ms | One backup | 6.61 | 10 | 503.18 ms | 504.14 ms | 400 |

**20 ms.** The primary supplied shard 2 in all 100 feeds. The coordinator
used a 10 ms backup timer, and both copies had the same wait. Median and
P99 latency differed by less than 0.5 ms between policies. With a single
run and no winning replica responses, those differences do not establish
a latency benefit.

**750 ms.** Both copies missed the 500 ms cutoff on every feed. The
coordinator merged shards 0 and 1 and returned ten items each time. Both
policies missed 339 original positions across 95 users, including 33
first-place videos. Neither policy exceeded the client budget. The 90
requests that missed the combined target failed the overlap condition.
For user 10, videos 291, 1836 and 1674 remained absent with either policy.

## What changed relative to a healthy replica?

| Delay on primary | Replica delay | Replica wins | Positions restored | Extra RPCs per 100 feeds |
|---|---|---:|---:|---:|
| 20 ms | 0 ms | 100 | 0 | 100 |
| 20 ms | 20 ms | 0 | 0 | 100 |
| 750 ms | 0 ms | 100 | 339 | 100 |
| 750 ms | 750 ms | 0 | 0 | 100 |

In the earlier run, a healthy replica beat a mildly delayed primary and
rescued the missing candidates when the primary was too late. With the
same fixed delay on both copies, the extra RPC still cost one additional
call per delayed feed, a 33.3% increase over three primary calls. Neither
the healthy nor recovery phases triggered a backup in this run. All 400
backup-enabled feeds in those phases matched the full ranking.

This experiment isolates one source of delay on a single machine with
synthetic data and light traffic. The 33.3% increase measures RPC volume.
We did not measure CPU cost or the effect on a saturated backend.

## Method and reproducibility

The coordinator and scoring code are unchanged from `e95f85b`. Each arm
used three local primary processes, plus a separate copy of shard 2 for
the backup policy. Both copies use the same 1,000 videos and scoring rule.
Only shard 2 was delayed. All services ran on loopback on macOS arm64
with Go 1.23.2 and Python 3.14.7.

Both policies replayed users 1–100, seed 5260, over the same 3,000-video
catalog. Each process group stayed up through healthy, delayed and
recovery phases. Before each phase the runner checked each server's
acknowledgment of the delay setting. The injected wait starts when a
request reaches a server, so the replica starts its wait later. The
baseline has no replica. Neither policy changes the 500 ms collection
cutoff. If shard 2 is still pending at 10 ms, the coordinator sends one
backup. The first successful response for shard 2 wins and cancels the
other attempt. At the cutoff, the coordinator cancels any remaining calls.

Requests were sequential. The planned gaps for both policies were 15 ms
before and after the fault, 40 ms during the 20 ms injection and 550 ms
during the 750 ms injection. Compare policies within each delay level.
Client times include response decoding. P99 uses the 99th smallest time
in each sample of 100. An on-time match must finish within 550 ms and
retain at least nine of the ten reference IDs. The 550 ms budget scores
observed responses. It does not change the collection cutoff.

From the repository root, choose an unused output path.

```sh
python3 -m unittest test_compare
python3 compare.py --delay-replica --seed 5260 --users 100 --hedge-ms 10 --cutoff-ms 500 --budget-ms 550 --output replay-both-slow
```

- [Paired requests](pairs.jsonl) include both returned lists, the offline
  top ten, scheduled and actual start offsets, and the delay for each
  copy. A null `replica_delay_ms` means there was no replica.
- [Phase summaries](summary.json) report the three primary counters
  followed by the replica counter when enabled. These count candidate
  requests only. `backup_sent` counts coordinator dispatches.
  `target_missed` counts feeds with no usable response from shard 2,
  even if the other two shards happened to supply all ten original IDs.
- [Healthy-replica results](../one-backup/README.md) use the same users,
  planned arrival offsets and thresholds. Omitting `--delay-replica`
  reproduces that placement.
