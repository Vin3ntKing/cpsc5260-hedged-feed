# A single backup for a slow feed shard

[Figures and tables](paper/figures-and-tables.pdf) · [Across-seed statistics](summary.csv) · [Individual runs](by_seed.csv) · [Shard placement](placement.csv)

## Findings

All 14,400 feeds returned within 550 ms. Every failure of the combined
target came from missing too many of the reference videos. We verified
all 7,200 pairs against independent full-catalog and partial rankings,
including the recovered IDs and the per-phase RPC counts.

**Full replay.** The primary metric includes the healthy, delayed and
recovery phases. Entries show the mean pass rate ± sample SD across
seeds. An omitted SD is zero.

| Primary delay | Placement | No backup | Healthy replica | Equally delayed replica |
|---|---|---:|---:|---:|
| 20 ms | Both layouts | 100% | 100% | 100% |
| 750 ms | Uniform | 70.67 ± 1.15% | 100% | 70.67 ± 1.15% |
| 750 ms | Skewed | 66.67% | 100% | 66.67% |

**During the 750 ms fault.** With a healthy replica, one backup restored
the complete top ten on every request. Each row below compares 100
delayed feeds per policy and seed. The overlap is the number of original
top-ten IDs per feed. The last column counts restored positions per
100 feeds.

| Placement | Pass rate, base → backup | Overlap, base → backup | P99 in ms, base → backup | Positions restored |
|---|---:|---:|---:|---:|
| Uniform | 12.00 ± 3.46% → 100% | 6.72 ± 0.10 → 10 | 503.67 ± 0.06 → 15.09 ± 0.35 | 327.7 ± 10.3 |
| Skewed | 0% → 100% | 3.49 ± 0.23 → 10 | 504.05 ± 0.19 → 15.45 ± 1.30 | 651.3 ± 22.8 |

With identical RPC counts, the backup restored 1.99 times as many
positions under skew (ratio of means). The paired difference was
323.7 ± 15.9 positions per 100 feeds. Uniform placement left 10, 10
and 16 users with at most one reference video on shard 2. Under skew,
every user depended on shard 2 for at least two. This explains the zero
pass rate when both copies missed the cutoff. With a 750 ms delay on
both copies, the backup restored no videos in either layout.

**During the 20 ms fault.** The primary met the cutoff in both layouts.
Every feed was complete even without a backup. With a healthy replica,
the paired P99 reduction was 10.89 ± 0.08 ms for uniform placement and
11.11 ± 1.22 ms for skewed placement. When equally delayed, the replica
always lost to the primary. The mean P99 changes in the two layouts
were under half a millisecond and went in opposite directions.

**Cost.** Every 100 delayed feeds triggered 100 extra RPCs, taking
candidate calls from 300 to 400 (+33.3%). No backups fired outside the
fault. Across the whole replay the backup policy issued 2,400 extra calls
for 7,200 feeds, or 33.3 per 100 feeds (+11.1% over the 21,600 primary
calls). The replica served all 1,200 backups in which it was healthy
and won none of the 1,200 where it had the same delay as the primary.

## Experiment

For a fixed collection cutoff, how much of the reference top ten can one
backup recover, and what does it cost in client latency and candidate RPCs?

The coordinator asks three primaries for ten candidates each. The baseline
stops when all three respond or 500 ms elapse. The second policy also sends
one request to a copy of shard 2 if that shard is still pending at 10 ms.
The first successful copy supplies shard 2's result. Both policies use the
same cutoff. We count a feed as successful if it finishes within 550 ms
and shares at least nine video IDs with the exhaustive top ten. The client
budget is a scoring rule. A response can finish on time and miss shard 2.

- **Catalog.** Each seed (5260, 42, 2026) generates scores for 100 users
  and 3,000 videos. Uniform placement distributes video IDs cyclically.
  Skewed placement moves the 450 videos with the highest peak scores across
  these same users onto shard 2. Swaps keep all three shards at 1,000
  videos. The full ranking for a given user and seed stays fixed. This is
  a deliberate stress case constructed from the replay cohort.
- **Fault.** Add 20 or 750 ms to shard 2. The replica either has no
  injected delay (`healthy`) or receives the same injection (`equal`).
  The baseline is replayed for each comparison and never calls a replica.
- **Replay.** Each policy runs 100 healthy, 100 delayed and 100 recovery
  requests in the same user order. Planned gaps are 15 ms outside the
  fault, 40 ms for a 20 ms delay and 550 ms for a 750 ms delay. A client
  finishes its current request before starting the next. The baseline
  runs first. Request pairs match on seed, layout, fault, phase and user.
- **Environment.** Local Go processes over loopback on one Apple Silicon
  Mac, Go 1.23.2 and Python 3.14.7. The three seed replays start 18 s apart
  and rotate the order of layout and replica conditions. All three seeds
  were rerun together, including 5260. Earlier single-seed results are
  excluded. The largest observed gap between the planned and actual
  request start was 12.792 ms. The Go services and replay logic were
  unchanged from revision `8a10c81`.

## Reading the data

[Raw runs](raw/) are grouped by seed, layout and replica condition.
Each `pairs.jsonl` contains both delay levels. The corresponding
`summary.json` includes physical server counts. Skewed runs also include
the video-to-shard map in `owners.json`.

- `by_seed.csv` has one row per seed, layout, replica condition, primary
  delay and phase. The `all` row recomputes the metrics over 300 responses
  per policy. It includes the other three phases.
- `summary.csv` gives the unweighted mean, sample SD (denominator 2),
  minimum and maximum across the three seeds. We compute gains within
  each seed first. Positive `p99_saved_ms` means a faster backup policy.
  P99 is the nearest-rank 99th of 100 timings per phase, or 297th of 300
  for the whole run. The reported P99 mean averages three such values.
- `placement.csv` counts each user once per seed and layout. Recovered
  slots count user–video pairs, so the same video may help several users.
  Extra RPCs count backup dispatches per 100 feeds. Wins count feeds
  where the replica supplied the result.

Each seed was run once per condition. The SD combines differences in the
synthetic catalogs and timing variation on the shared host. A phase P99
is the second-slowest response. Treat small timing differences
cautiously. These runs measure request counts and low-concurrency loopback
latencies. They do not measure CPU overhead or predict production traffic.

## Reproduction and paper assets

From the repository root, regenerate the CSVs and artwork from these
recordings with the following commands. Only the second command requires
pdfLaTeX with TikZ, Latin Modern, geometry, caption and booktabs.

```sh
python3 summarize_multiseed.py results/multiseed
python3 make_paper.py results/multiseed
```

For a new measurement, run `python3 run_multiseed.py --output replay-matrix/raw`
and use `replay-matrix` as the root for both commands above. The runner
requires a new directory. The optional `--serial` flag changes host
concurrency. Keep serial measurements separate from this run.

The [paper directory](paper/) has three vector figures and three LaTeX
table fragments. To reuse them, load `graphicx` and `booktabs` and use
a full-width float. Captions and units are in the [preview source](../../paper_preview.tex).

```tex
\includegraphics[width=\linewidth]{results/multiseed/paper/fig-quality.pdf}
\input{results/multiseed/paper/table-quality.tex}
```

The other figures are [placement](paper/fig-placement.pdf) and
[latency](paper/fig-latency.pdf). The remaining tables cover
[latency and calls](paper/table-cost.tex) and [seed details](paper/table-seeds.tex).
