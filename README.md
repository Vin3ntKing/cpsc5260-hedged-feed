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

## Acknowledgment

OpenAI Codex assisted with the baseline design, implementation, tests,
independent Python verifier, and local checks. This project uses no Lab 1
code. See the [course AI policy](https://github.com/yryang/cs426-fall26/blob/main/labs/collaboration_and_ai_policy.md).
