# Video feed retrieval — no-backup baseline

One Go coordinator sends a single HTTP request to each of three Go shard
processes in parallel. Each shard returns its best 10 videos. The coordinator
ranks at most 30 candidates and returns the best 10, along with the IDs of
the shards that contributed. There are no retries or replicas.

## Check correctness locally

Use Go 1.22+ and Python 3.9+ on macOS or Linux. Both programs use only
standard libraries. Run these commands from the repository root.

```sh
python3 verify.py
go test -race ./...
go vet ./...
```

If Go is outside your PATH, set `GO=/absolute/path/to/go` for `verify.py`.
The verifier builds both binaries in a temporary directory, starts four
processes on ephemeral loopback ports, then stops them and removes the
binaries. The default run checks users 1 through 100 with seed 5260.
To repeat with other seeds, run

```sh
python3 verify.py --seed 42 --users 100
python3 verify.py --seed 2026 --users 100
```

The Python reference scores and sorts every video independently of the Go
code. It also checks each shard directly for the first user. Every feed
response must include shards `[0, 1, 2]` and match **all ten IDs and scores
in order**. Any mismatch exits with an error. `ties_at_10_11` counts users
whose tenth and eleventh videos have equal scores. These runs check
correctness only. The 9/10 threshold from the proposed experiment does
not apply here.

## Ranking rule

- Video IDs are 1 through 3000. Shard `(id - 1) % 3` owns the video.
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
go run ./cmd/shard -id 2 -listen 127.0.0.1:8102
go run ./cmd/coordinator -shards http://127.0.0.1:8100,http://127.0.0.1:8101,http://127.0.0.1:8102
```

Query the coordinator or inspect one shard directly from another terminal.
Use Ctrl-C to stop the servers.

```sh
curl 'http://127.0.0.1:8080/feed?user=1'
curl -X POST 'http://127.0.0.1:8100/candidates?user=1'
```

The coordinator stops collecting when all calls finish or the shared
`-cutoff` expires. The 500 ms default gives the local correctness check
room to run. It is not a measured latency target. A partial response lists
only contributing shards. With no successful shard, the service returns
HTTP 503.

## Measure the loss from one slow shard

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

## Acknowledgment

OpenAI Codex assisted with the baseline design, implementation, tests,
independent Python verifier, delay injection, local runs and results
analysis. This project uses no Lab 1 code. See the
[course AI policy](https://github.com/yryang/cs426-fall26/blob/main/labs/collaboration_and_ai_policy.md).
