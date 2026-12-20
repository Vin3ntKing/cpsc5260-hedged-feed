# A local replay near the 500 ms cutoff

On this Mac, increasing the injected delay from 497 to 498 ms reduced
the number of passing baseline pages from 100 to 17 in the first run
and from 100 to 19 in a separate repeat. One backup kept all 100 pages
complete at both delays in both runs.

A page passes if it arrives within 550 ms and contains at least nine of
the ten highest-ranked videos in the full catalog. The coordinator stops
collecting shard replies at 500 ms. The delay timer starts later, when
shard 2 receives its request. Scoring, communication and scheduling also
use some of that window. The client measures the whole request, so it
can receive a complete page after 500 ms.

## Results during the fault

Each row covers 100 users per policy. The first seven rows make up the
[initial sweep](comparison.csv). I chose the last two conditions for a
[separate repeat](repeat-01/comparison.csv) after seeing the change in
the first run. I reversed their order and kept the same users.

| Run | Delay (ms) | Baseline missed shard 2 | Baseline passes | Mean baseline overlap | Extra passes with backup | Slots restored | p99 (ms), baseline → backup |
|---|---:|---:|---:|---:|---:|---:|---:|
| Initial | 490 | 0 | 100 | 10.00 | 0 | 0 | 495.186 → 14.429 |
| Initial | 495 | 0 | 100 | 10.00 | 0 | 0 | 499.605 → 14.232 |
| Initial | 496 | 0 | 100 | 10.00 | 0 | 0 | 500.256 → 14.280 |
| Initial | 497 | 0 | 100 | 10.00 | 0 | 0 | 501.579 → 14.523 |
| Initial | 498 | 93 | 17 | 6.89 | 83 | 311 | 503.614 → 14.702 |
| Initial | 499 | 100 | 10 | 6.61 | 90 | 339 | 503.989 → 14.459 |
| Initial | 500 | 100 | 10 | 6.61 | 90 | 339 | 503.666 → 14.821 |
| Repeat | 497 | 0 | 100 | 10.00 | 0 | 0 | 501.598 → 15.106 |
| Repeat | 498 | 91 | 19 | 6.91 | 81 | 309 | 503.170 → 14.761 |

The coordinator sent 100 backup requests in each row, bringing candidate
calls from 300 to 400 per 100 feeds. The replica won every time and all
backup pages matched the full top ten. At 497 ms the policy reduced
latency but recovered no missing videos. At
498 ms the first run recovered 311 user–video pairs across 88 pages.
Of the 93 pages missing shard 2, five already contained all ten videos
and five contained nine. This explains why 83 more pages passed.

For user 1, the baseline took 500.081 ms at 497 ms and returned all ten
videos. At 498 ms it took 501.406 ms and omitted ranks 6–9. The backup
returned all ten in 12.984 ms. Both baseline requests met the client
budget.

All 5,400 responses across the three phases arrived within 550 ms.
No backup fired in the healthy or recovery phases. The p99 for each
phase is the second slowest of 100 completed requests, including pages
below the overlap threshold. These observations cover one seed, one
machine, low concurrency and a healthy replica. The transition can shift
with the execution environment and load.

## Setup and reproduction

The Go services and replay code came from `2d2e571`. I used Go 1.23.2
and Python 3.14.7 on macOS arm64. The uniform catalog contains 3,000
videos, with seed 5260 and users 1–100. Only the primary of shard 2
was delayed. The coordinator could send a single backup after 10 ms.

For each delay, two separate sets of Go services ran concurrently on
loopback. The backup run started about 250 ms after the baseline to
stagger arrivals. The main three-seed experiment ran the policies
sequentially. Both clients used the same phase-relative schedule,
with 100 requests per phase and planned gaps of 15 ms before and after
the fault and the injected delay plus 20 ms during it. The initial
order was 498, 490, 499, 495, 500, 497, 496 ms.

The [initial records](raw/) and [repeat records](repeat-01/raw/) each
contain one directory per delay. In each directory, `pairs.jsonl` holds
the paired responses and `summary.json` records settings, server counts
and phase statistics. In the CSV files, select `phase=delayed` for the
table above. `*_accepted_over_500ms` counts requests that included shard
2 despite a client time over 500 ms.

From the repository root, verify the archives offline with Python 3.9+
and the standard library. The [analyzer](../../analyze_near_deadline.py)
independently ranks the catalog, checks missing and restored IDs and RPC
counts, and compares the recomputed CSV bytes with the originals.

```sh
python3 -B analyze_near_deadline.py results/near-deadline/raw --check
python3 -B analyze_near_deadline.py results/near-deadline/repeat-01/raw --check
```

For fresh measurements, use a new directory and put Go 1.22+ on the
PATH. The [runner](../../run_near_deadline.py) builds the two binaries
locally. The following commands keep the two rounds separate.

```sh
python3 -B run_near_deadline.py --output ../near-replay/raw
python3 -B analyze_near_deadline.py ../near-replay/raw
python3 -B run_near_deadline.py --output ../near-replay/repeat-01/raw --delays 497 498
python3 -B analyze_near_deadline.py ../near-replay/repeat-01/raw
```
