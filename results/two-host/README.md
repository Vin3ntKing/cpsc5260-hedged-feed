# Shard 2 on two hosts

On December 20, 2026, I replayed the same 300 requests under each policy
on the course cluster. All 600 ranked lists matched the corresponding
local results, including order and scores. A healthy replica raised the
pass rate from 70% to 100% at a cost of 100 additional calls over 300 feeds.

## Matched measurements

A page passes if it contains at least nine of the reference top ten IDs
and arrives within 550 ms. Each policy served 100 feeds before, 100 during
and 100 after the fault. The table reports p99 over all completed requests
in each window, including pages that failed the overlap threshold.

| Window | Environment | Policy | Passes | Mean overlap | p99 (ms) | Extra RPCs per 100 feeds |
|---|---|---|---:|---:|---:|---:|
| Full replay | Local | No backup | 210/300 | 8.87 | 503.431 | 0 |
| Full replay | Local | One backup | 300/300 | 10.00 | 15.200 | 33.33 |
| Full replay | Two hosts | No backup | 210/300 | 8.87 | 503.669 | 0 |
| Full replay | Two hosts | One backup | 300/300 | 10.00 | 16.585 | 33.33 |
| Fault | Local | No backup | 10/100 | 6.61 | 503.717 | 0 |
| Fault | Local | One backup | 100/100 | 10.00 | 15.454 | 100 |
| Fault | Two hosts | No backup | 10/100 | 6.61 | 503.758 | 0 |
| Fault | Two hosts | One backup | 100/100 | 10.00 | 17.028 | 100 |

All 600 responses from the cluster arrived within budget. During the
fault, the replica received and won 100 backup calls. Five baseline pages
already had all ten matches, five had nine, and 90 had fewer than nine.
The replica restored 339 missing user–video pairs, including 33 first
choices. No backups fired outside the fault. One preflight probe is
excluded from the counters.

With one backup, full-replay p99 was 1.385 ms higher on the cluster.
The machines and execution environments also changed, so this difference
cannot isolate network cost. This single replay covers one seed, uniform
placement and a healthy replica. It does not establish the same outcome
under shared slowdowns or heavier traffic.

## Reproduction and data

The replay used version `3d73301` of the controller and worker code.
The [Slurm launcher](../../run_slurm.py) ran the client, coordinator and
primaries on penny1 and the shard 2 replica on penny2. Candidate traffic
went directly between nodes over HTTP. [Job 274](scheduler.txt) completed
in 121 seconds with four CPUs and 40 GB per node and no GPUs.

* [Two-host pairs](pairs.jsonl) contain one record per matched baseline
  and backup request. [Run settings and counters](summary.json) include
  the local source checksum. [Allocation metadata](slurm.json) records
  the roles and resource request.
* [Local pairs](../multiseed/raw/5260/uniform/one-backup/pairs.jsonl) and
  [settings](../multiseed/raw/5260/uniform/one-backup/summary.json) come
  from the three-seed experiment. The checksum covers the entire local
  file. Select the 300 pairs with `run_delay_ms == 750` to reproduce the
  comparison. Both runs use users 1–100, a 10 ms trigger and a 500 ms cutoff.
* [Comparison CSV](comparison.csv) includes each phase and the full replay
  for both environments. From the repository root, run
  `python3 -B -m unittest test_slurm` to reconstruct all eight rows and
  check them against the archive offline. See the
  [launch instructions](../../CROSS_MACHINE.md) for a new run.
