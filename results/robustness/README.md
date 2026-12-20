# Pass thresholds and held-out users

[Two-page preview](paper/figures-and-tables.pdf) · [Recorded pass rates](thresholds.csv) · [Offline ranking quality](cohorts.csv)

## Reproduce the analysis

From the repository root, use Python 3.9 or later. The analysis reads
the [original recordings](../multiseed/raw/) from revision `61ad962`
and uses only the standard library. It starts no servers and makes no
network requests. Only the last command needs pdfLaTeX with TikZ, Latin
Modern, geometry, caption and booktabs.

```sh
python3 -B -m unittest test_compare test_multiseed test_robustness
python3 -B analyze_robustness.py
python3 -B make_robustness_paper.py
```

These commands regenerate the seven CSVs here and six files in `paper/`.
To compare a second build with this copy, choose a fresh output directory.

```sh
python3 -B analyze_robustness.py --raw results/multiseed/raw --output checks
python3 -B make_robustness_paper.py checks
```

The recorded replay and the offline check share the same three seeds
(5260, 42, 2026) and the same shard maps. Each table pools counts across
seeds. Means and sample standard deviations use three equally sized runs
with divisor 2 for the variance. Each gap subtracts uniform from skewed
within the same seed before averaging. The SD describes the observed
spread across those seeds.

## 1. Rescore the recorded feeds

The original criterion requires at least **9 of the reference top 10**
by **550 ms**. The additional 8 and 10 cutoffs are post hoc checks.
All three use the same 7,200 matched pairs (14,400 responses). Each
response is checked against an exhaustive ranking of its contributing
shards. Overlap is recomputed by video ID against the full top ten.
For every recorded phase the 9-ID counts and backup dispatch counts
must agree with the original run summary.

During the 750 ms fault with a healthy replica, each layout triggered
300 extra candidate RPCs for 300 feeds. One backup passed on all 300
at each threshold. The same responses give different gains depending
on the minimum acceptable overlap.

| Minimum IDs | Uniform baseline | Skewed baseline | Uniform gain (pp) | Skewed gain (pp) | Paired gap (pp) |
|---:|---:|---:|---:|---:|---:|
| 8 | 95/300 | 4/300 | 68.33 ± 5.69 | 98.67 ± 0.58 | 30.33 ± 5.13 |
| **9** | **36/300** | **0/300** | **88.00 ± 3.46** | **100 ± 0** | **12.00 ± 3.46** |
| 10 | 11/300 | 0/300 | 96.33 ± 1.15 | 100 ± 0 | 3.67 ± 1.15 |

The stricter threshold leaves fewer baseline passes in either layout.
At 9 IDs, a backup turned 264 failures into passes under uniform placement
and 300 under skew (1.14×). It restored 983 and 1,954 user–video pairs
(1.99×), including 100 and 299 top-ranked IDs (2.99×). These ratios
divide pooled counts. An ID that restores a list from nine to ten
helps overlap while leaving its primary pass decision unchanged.

Across all three phases each layout includes 900 feeds per policy.
At 9 IDs baseline passes were 636/900 and 600/900. The healthy replica
raised both to 900/900. At 20 ms both policies passed every threshold.
Giving both copies the same delay changed zero pass decisions at either
delay, despite the same number of extra calls during the fault.

## 2. Keep the original placement fixed for a new cohort

For each seed the program checks the two recorded skewed ownership files
against each other and against the placement built from users 1–100 only.
The 450 videos with the highest peak scores across those users were
placed on shard 2. The original uniform assignment cycles through shards
0, 1 and 2. Both maps keep 1,000 videos on each shard. No score from
users 101–200 participates in placement.

Each user has one full ordering of all 3,000 videos per seed, shared
between layouts. The program removes shard 2 and reranks the available
videos in the same order. If shard 2 contains `m` reference IDs,
the remaining top ten must retain exactly `10 - m`. This is checked
for all 1,200 user–seed–layout combinations.

| Users | Uniform IDs on shard 2 | Skewed IDs on shard 2 | Paired gap (IDs per list) | Retain ≥9 without shard 2, uniform / skewed |
|---|---:|---:|---:|---:|
| 1–100 | 3.28 ± 0.10 | 6.51 ± 0.23 | +3.24 ± 0.16 | 36/300 and 0/300 |
| 101–200 | 3.36 ± 0.20 | 3.22 ± 0.13 | −0.14 ± 0.07 | 29/300 and 34/300 |

The large concentration effect is specific to the users whose scores
determined the placement. The synthetic scores have no shared popularity
or interest model. The small difference for the second cohort gives
little basis for preferring either layout in general. The held-out
results describe ranking alone. They provide no new latency, RPC or
on-time measurements.

## Reading the files

- [Thresholds by seed](thresholds_by_seed.csv) and [pooled results](thresholds.csv)
  cover both delays, both replica conditions, two layouts and all thresholds.
  Filter on one threshold and either `all` or one of `healthy`, `delayed`,
  `recovery`. Summing across thresholds or adding `all` to its phases
  would count the same traffic more than once. `new_pass` and `lost_pass`
  count opposite changes in the paired outcomes. Gain is the difference
  in pass rates in percentage points. [Threshold gaps](threshold_gaps.csv)
  give each seed's difference in gains.
- [Per-user rankings](users.csv) record the full top-ten IDs in rank order,
  shard 2's share, whether it holds the first ID, and overlap without it.
  [Per-seed](cohorts_by_seed.csv), [pooled](cohorts.csv) and [paired](cohort_gaps.csv)
  results summarize these rankings. `retain_*` ignores timing. Each
  `*_pct` gap is measured in percentage points.
- [Threshold figure](paper/fig-thresholds.pdf) and [held-out figure](paper/fig-heldout.pdf)
  are standalone vector PDFs. The [threshold](paper/table-thresholds.tex),
  [recovery](paper/table-recovery.tex) and [cohort](paper/table-heldout.tex)
  tables are LaTeX fragments for `\input` with `booktabs`. The separate
  [preview template](../../robustness_preview.tex) includes captions.
