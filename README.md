# Backup requests for slow shards in a video feed

One Go coordinator queries three candidate shards in parallel. Each shard
returns its best 10 videos. The coordinator ranks at most 30 candidates
and returns the best 10, along with the logical shards that contributed.
The default policy sends only the three primary requests. An optional
fourth shard process serves a second copy of shard 2.

## Three-seed evaluation

The [complete comparison](results/multiseed/README.md) covers seeds
5260, 42 and 2026, both placements, both delay levels and both replica
conditions. It includes a [two-page set of figures and tables](results/multiseed/paper/figures-and-tables.pdf)
and [per-seed measurements](results/multiseed/by_seed.csv). The earlier
single-seed experiments below are separate runs.

```sh
python3 run_multiseed.py --output replay-matrix/raw
python3 summarize_multiseed.py replay-matrix
python3 make_paper.py replay-matrix
```

Use a new output directory. Only the last command needs LaTeX.

The [threshold and held-out user checks](results/robustness/README.md)
rescore the archived responses at 8, 9 and 10 IDs, then test the frozen
shard maps on users 101–200 offline. The [supplementary figures and
tables](results/robustness/paper/figures-and-tables.pdf) give separate
results for the measured replay and the offline rankings.

## Two-host validation

In the [two-host replay](results/two-host/README.md), all 600 ranked lists
matched their local counterparts. Moving the healthy replica to a second
machine preserved the gain from 210 to 300 passing pages out of 300.
The backup policy used 100 extra RPCs. See the
[local and cluster measurements](results/two-host/comparison.csv) and
[instructions for Slurm, direct SSH or a local rehearsal](CROSS_MACHINE.md).

## Near the collection cutoff

In a [local sweep near 500 ms](results/near-deadline/README.md), all 100
baseline pages passed at 497 ms of injected delay. At 498 ms, 17 passed
in the [first run](results/near-deadline/comparison.csv) and 19 in the
[repeat](results/near-deadline/repeat-01/comparison.csv). With one healthy
replica, all 100 passed in each delayed phase at a cost of 100 extra RPCs.

## Compare the two policies

In the [healthy-replica experiment](results/one-backup/README.md), a backup restored
all 339 missing top-ten positions when shard 2 was delayed by 750 ms.
At 20 ms the original lists were complete, and a backup cut median
latency by about 10 ms. Both delayed phases used 100 extra candidate
RPCs per 100 feed requests.

When [both copies had the same delay](results/both-slow/README.md), the
replica received 200 extra RPCs across the two delayed phases and won
none of them. Every feed matched its no-backup result, including the
339 missing positions at 750 ms. Candidate RPC volume rose by 33.3%
during each delayed phase.

From the repository root, choose a new output directory for each run.

```sh
python3 compare.py --output replay
python3 compare.py --delay-replica --output replay-both-slow
```

Each command takes about two minutes on a laptop. Both replay 20 ms
and 750 ms primary delays with and without a backup. By default the
replica stays healthy. With `--delay-replica`, both copies of shard 2
wait the same amount of time after receiving a candidate request.
The replica uses the primary's seed, video IDs and scoring rule.
Each run includes 100 users per phase, in the same order before, during
and after the delay. The output directory contains per-user comparisons
in `pairs.jsonl` and phase totals in `summary.json`.

## Change where high-scoring videos live

The [skewed placement experiment](results/skewed/README.md) repeats both
faults after moving high-scoring videos to shard 2. All shards still hold
1,000 videos. For seed 5260 and users 1–100, shard 2 supplies 676 of the
1,000 top-ten positions, up from 339. The full top ten stays identical
for each user.

With a 750 ms primary delay, a healthy replica restored all 676 missing
positions for 100 extra RPCs. When both copies were delayed by 750 ms,
the same 100 extra calls restored none. We used the replay users' scores
to construct this stress test, so the concentration is intentional.

```sh
python3 verify.py --layout skewed
python3 compare.py --layout skewed --output replay-skewed
python3 compare.py --layout skewed --delay-replica --output replay-skewed-both
```

The runner freezes the placement before starting any servers. The
skewed runs save `owners.json`, an array indexed by video ID minus one.
For manual runs, pass the same `-owners=path/to/owners.json` to the
three primary shard processes and the optional replica. The coordinator
does not need the map.

## Backup behavior

The backup timer starts with candidate collection. If shard 2 is still
pending at 10 ms, the coordinator dispatches one request to its replica.
The first successful response for that shard wins and cancels its peer.
An early error before the trigger does not cause a retry. Both attempts
share the original cutoff. Only one list from shard 2 enters the merge.
In the response, `backup_sent` and `backup_won` are omitted when false.

## Check correctness locally

Use Go 1.22+ and Python 3.9+ on macOS or Linux. Both programs use only
standard libraries. Run these commands from the repository root.

```sh
python3 verify.py
python3 -m unittest discover
go test -race ./...
go vet ./...
```

If Go is outside your PATH, set `GO=/absolute/path/to/go` for the Python scripts.
The verifier builds both binaries in a temporary directory, starts four
processes on ephemeral loopback ports, then stops them and removes the
binaries. The default run checks users 1 through 100 with seed 5260.
To repeat with other seeds, run

```sh
python3 verify.py --seed 42 --users 100
python3 verify.py --seed 2026 --users 100
```

The Python reference scores and sorts every video independently of the Go
code. It checks each shard directly for the first user in the default
layout and for every user in the skewed layout. Every feed
response must include shards `[0, 1, 2]` and match **all ten IDs and scores
in order**. Any mismatch exits with an error. `ties_at_10_11` counts users
whose tenth and eleventh videos have equal scores. These runs check
correctness only. The 9/10 threshold from the proposed experiment does
not apply here.

## Ranking rule

- Video IDs are 1 through 3000. By default shard `(id - 1) % 3` owns
  the video. With a placement file, shard `owners[id - 1]` owns it.
- The synthetic integer score is the first 12 bits of SHA-256 over the
  ASCII string `seed:user:id` with decimal integers, e.g. `5260:1:448`.
- Higher score wins. For equal scores, smaller video ID wins.

A video outside its shard's top ten has at least ten videos ahead of it on
that shard under the same total order. It therefore cannot enter the
global top ten. This argument requires all three shards to respond.

## Inspect a single request

Run each server in its own terminal. All shards must use the same seed.
Each process prints its URL once it is listening.

```sh
go run ./cmd/shard -id 0 -listen 127.0.0.1:8100
go run ./cmd/shard -id 1 -listen 127.0.0.1:8101
go run ./cmd/shard -id 2 -listen 127.0.0.1:8102 -enable-delay
go run ./cmd/coordinator -shards http://127.0.0.1:8100,http://127.0.0.1:8101,http://127.0.0.1:8102
```

For the backup policy, also start the replica below and replace the
coordinator command above with the second command here.

```sh
go run ./cmd/shard -id 2 -listen 127.0.0.1:8103
go run ./cmd/coordinator -shards http://127.0.0.1:8100,http://127.0.0.1:8101,http://127.0.0.1:8102 -replica http://127.0.0.1:8103 -hedge-after 10ms
```

Query the coordinator or inspect one shard directly from another terminal.
Use Ctrl-C to stop the servers.

```sh
curl 'http://127.0.0.1:8080/feed?user=1'
curl -X POST 'http://127.0.0.1:8100/candidates?user=1'
curl -X PUT 'http://127.0.0.1:8102/delay?ms=750'
curl 'http://127.0.0.1:8080/feed?user=10'
curl -X PUT 'http://127.0.0.1:8102/delay?ms=0'
```

The coordinator stops collecting when every logical shard has a result
or has exhausted its attempts, or the shared `-cutoff` expires.
The 500 ms default gives the local correctness check
room to run. It is not a measured latency target. A partial response lists
only contributing shards. With no successful shard, the service returns
HTTP 503.

## Reproduce the original no-backup experiment

With a 750 ms delay on shard 2 and a 500 ms collection cutoff, all 100
requests still returned ten videos. On average, only 6.61 of those IDs
matched the full top ten. See the [experiment results and raw records](results/no-backup/README.md).

Run the same users in order with no delay, with delay, and again after
clearing it. Each command keeps the same four processes alive across its
three phases. Use a new output path or omit `--output` for a summary only.

```sh
python3 slow_shard.py --target 2 --cutoff-ms 500 --delay-ms 20 --output short.jsonl
python3 slow_shard.py --target 2 --cutoff-ms 500 --delay-ms 750 --output slow.jsonl
```

Both runs default to seed 5260 and users 1–100. The long run takes about
50 seconds since requests are sequential. Only the target starts with
`-enable-delay`. On a loopback address, `PUT /delay?ms=N` sets the wait
before scoring for subsequent requests. Zero clears it. Cancellation stops
the wait. The coordinator and ranking rule stay unchanged.

The checker compares every response to an exhaustive sort over the shards
that contributed. It separately measures overlap by video ID against the
full catalog. A target miss can cost zero videos. The per-request JSONL
includes the original ranks, IDs and scores of missing videos, both lists,
the contributing shards and elapsed client time. The checker compares
the target's RPC count to the number of feed requests in each phase.
An unexpected shard loss, wrong ranking or failed request stops the check.

`overlap_ge9` counts lists retaining at least nine original IDs. The cutoff
limits shard collection only. This check does not impose a client latency
budget or measure the final on-time coverage metric.
