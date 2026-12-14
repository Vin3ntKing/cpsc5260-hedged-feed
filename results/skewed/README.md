# When shard 2 holds more of the best videos

With a 750 ms primary delay and a healthy replica, 100 extra RPCs
restored 676 missing top-ten positions across 100 feeds. The same
number of backup calls restored 339 positions in the original layout.
Both layouts used the same 100 users, scores, full rankings, planned
request offsets, and 3,000 videos. Only the assignment of videos to
shards changed.

## Delayed phases

Each arrow shows the result without a backup followed by the result
with one backup allowed. Each policy served 100 feeds per row. The
replica delay applies only to the backup policy.

A feed passes if it finishes within 550 ms
and includes at least nine of its original ten video IDs. Mean overlap
counts the number of those IDs returned. Extra RPCs count the additional
candidate calls per 100 feeds.

| Primary / replica delay | Mean overlap | Pass rate | P99 (ms) | Replica wins | Extra RPCs |
|---|---:|---:|---:|---:|---:|
| 20 / 0 ms | 10 → 10 | 100% → 100% | 25.05 → 13.79 | 100 | 100 |
| 20 / 20 ms | 10 → 10 | 100% → 100% | 24.02 → 24.15 | 0 | 100 |
| 750 / 0 ms | 3.24 → 10 | 0% → 100% | 503.46 → 14.29 | 100 | 100 |
| 750 / 750 ms | 3.24 → 3.24 | 0% → 0% | 503.69 → 503.78 | 0 | 100 |

At 20 ms, the primary could finish before the cutoff. A healthy replica
reduced latency, but every feed was already complete. An equally delayed
replica lost to the primary every time.

At 750 ms, missing shard 2 left every user at least two videos short of
their reference top ten. Nine users lost all ten. The coordinator still
returned ten items using shards 0 and 1. A healthy replica restored all
676 positions (544 distinct videos), including the top-ranked video for
99 users. The original placement lost 33 first choices. This concentration
at rank one follows from selecting videos by peak score.

With both copies delayed by 750 ms, neither could make the 500 ms
cutoff. No missing videos returned. For all four delayed phases, the
replica received all 100 extra candidate calls, taking the total from
300 to 400 per phase (+33.3%). The counters measure request volume.
They do not tell us how much work was saved by cancellation.

## Entire replay

Each comparison includes a healthy phase, the delayed phase and a
recovery phase, with 100 requests per policy in each phase. All 2,400
feed requests returned within the client budget. No backups fired
outside the fault. Across all three phases of each scenario there were
100 extra calls per 300 feeds (33.3 extra per 100 feeds). The observed
deadline miss rate was 0%. Failures of the combined target came from
insufficient overlap.

| Primary / replica delay | Passes without backup | Passes with backup |
|---|---:|---:|
| 20 / 0 ms | 300/300 | 300/300 |
| 20 / 20 ms | 300/300 | 300/300 |
| 750 / 0 ms | 200/300 | 300/300 |
| 750 / 750 ms | 200/300 | 200/300 |

## How the layout is constructed

For each of the 3,000 videos, compute its maximum score across users
1–100 at seed 5260. Take the 450 highest maxima (15% of the catalog),
breaking ties by smaller video ID. This pool size was calibrated
offline to place roughly two thirds of the reference top-ten positions
on shard 2. We use this one setting for both policies and both faults.

Starting from the original modulo placement, move each selected video
outside shard 2 into shard 2. Exchange it with a video outside the
selected set on shard 2. Process both lists by increasing ID. For this
seed, 145 of the selected videos already lived on shard 2, giving 305
swaps. Every primary still scores 1,000 distinct videos per request.
The replica loads the same assignment as primary 2.

| Layout | Shard 0 | Shard 1 | Shard 2 | Reference positions |
|---|---:|---:|---:|---:|
| Original | 340 | 321 | 339 | 1,000 |
| Skewed | 154 | 170 | 676 | 1,000 |

The counts are (user, video) pairs. The same video can appear for
multiple users. The layout uses scores from the replay cohort on
purpose. It is a controlled stress test. It cannot estimate how often
such a placement would occur in a production feed or for new users.

## Reproduce

From the repository root, use fresh output directories.

```sh
python3 -m unittest test_compare
python3 verify.py --layout uniform
python3 verify.py --layout skewed
python3 compare.py --layout skewed --seed 5260 --users 100 --output replay-skewed
python3 compare.py --layout skewed --seed 5260 --users 100 --delay-replica --output replay-skewed-both
```

The coordinator starts one backup if shard 2 is pending after 10 ms.
Both policies stop collecting at 500 ms. The client scores the response
against a 550 ms budget. Each policy replays users 1–100 in order before,
during and after the fault, with the same planned start offsets. The
planned gaps are 15 ms in healthy and recovery phases, 40 ms for a 20 ms
fault and 550 ms for a 750 ms fault. P99 is the 99th smallest client time
in a phase of 100 requests. The workload is sequential on one machine.
Timing differences across runs should be treated as descriptive.

| Replica condition | Skewed placement | Original placement |
|---|---|---|
| Healthy | [Placement](one-backup/owners.json), [pairs](one-backup/pairs.jsonl), [summary](one-backup/summary.json) | [Report](../one-backup/README.md) |
| Same delay as primary | [Placement](both-slow/owners.json), [pairs](both-slow/pairs.jsonl), [summary](both-slow/summary.json) | [Report](../both-slow/README.md) |
