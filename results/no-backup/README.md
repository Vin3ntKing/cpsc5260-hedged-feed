# What drops out of the feed when one shard is late?

When shard 2 missed the collection cutoff, **95 of 100 feeds lost at least
one video from the full top ten**. All 100 still returned ten videos.
Checking response length alone would have missed the loss.

## Setup

On December 13, 2026, we ran the [no-backup coordinator](../../internal/feed/coordinator.go)
from baseline `ea3c335` with three local shard processes on macOS arm64
(Go 1.23.2, Python 3.14.7). The 3,000 synthetic videos were split evenly
by ID. The seed was 5260. Only shard 2 had delay control enabled.

Each run requested users 1–100 sequentially in each of three phases. We
added a wait before scoring on shard 2, then cleared it without restarting
any process. Each feed sent one request per shard. The coordinator stopped
collecting after 500 ms and canceled outstanding work. The two delay
settings ran separately.

## Results

Each row covers 100 feed requests. Overlap counts distinct video IDs
shared with the independently sorted full top ten. The 9/10 column
counts requests with at least nine matches. It measures list quality
only. The 500 ms cutoff applies to shard collection, and client time
also includes merging and returning the response.

| Run | Phase | Shard 2 absent | Mean overlap | ≥9/10 | Original #1 missing | Median client time |
|---|---|---:|---:|---:|---:|---:|
| 20 ms | Healthy | 0 | 10.00 | 100 | 0 | 0.7 ms |
| 20 ms | Delayed | 0 | 10.00 | 100 | 0 | 23.8 ms |
| 20 ms | Recovery | 0 | 10.00 | 100 | 0 | 0.8 ms |
| 750 ms | Healthy | 0 | 10.00 | 100 | 0 | 0.8 ms |
| 750 ms | Delayed | 100 | 6.61 | 10 | 33 | 502.9 ms |
| 750 ms | Recovery | 0 | 10.00 | 100 | 0 | 0.8 ms |

In the 750 ms delayed phase, all 339 missing positions belonged to shard 2.
The returned lists matched the exhaustive ranking over the other 2,000
videos, including scores and tie order. In 70 requests at least one of
the original top three was missing. Of the 33 requests that lost the
original first video, 26 had a lower top score and 7 had a tie.

| Videos lost per request | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Requests | 5 | 5 | 20 | 23 | 22 | 15 | 8 | 2 |

For user 10, videos 291, 1836 and 1674 disappeared from ranks 1, 6 and 9.
For user 6, shard 2 held none of the full top ten, so the list stayed
identical even though the same shard missed the cutoff. With one seed,
synthetic scores and sequential traffic, this experiment isolates the
effect of missing candidates. It cannot estimate production impact.

## Inspect or reproduce

The [20 ms records](shard2-20ms.jsonl) and [750 ms records](shard2-750ms.jsonl)
each contain 300 JSON lines in phase and user order. Each line includes
the run settings, contributing shards, client time, full and returned
lists, and missing videos with their original one-based ranks. The
runner checks the target RPC count at phase boundaries.

Run these commands from the repository root to repeat the experiment.
Choose new output filenames for subsequent runs. Latency varies by run.

```sh
python3 slow_shard.py --target 2 --seed 5260 --users 100 --cutoff-ms 500 --delay-ms 20 --output short.jsonl
python3 slow_shard.py --target 2 --seed 5260 --users 100 --cutoff-ms 500 --delay-ms 750 --output slow.jsonl
```

To inspect the saved results without starting any services, use the
same summary function as the runner from the repository root.

```sh
python3 - <<'PY'
import json
from itertools import groupby
from pathlib import Path
from slow_shard import summarize

for path in sorted(Path("results/no-backup").glob("*.jsonl")):
    print(path.name)
    with path.open() as records:
        for phase, rows in groupby(map(json.loads, records), key=lambda r: r["phase"]):
            summarize(list(rows))
PY
```
