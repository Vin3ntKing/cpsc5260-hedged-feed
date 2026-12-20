# Two-host validation of the slow-shard experiment

Run `run_cross_machine.py` from the project directory on the control computer.
It needs Go 1.22+, Python 3.9+ and, for the remote run, OpenSSH. Set `GO` to the
absolute path to the Go executable if it is outside your PATH. No packages
need to be installed on the cluster.

## Local rehearsal

Run the guardrail tests and a short end-to-end check before using either
server. These commands require no cluster account.

```sh
python3 -B -m unittest test_cross_machine
go test ./cmd/shard
python3 -B run_cross_machine.py --rehearse --users 3 --output ../smoke-01
```

Omit `--users 3` to replay all 100 users per phase. Both worker processes
use loopback. All new measurements carry the label `rehearsal`. The short
check compares only the first three users of each archived phase. It
should produce nine paired records and eight comparison rows. It does
not test SSH access or the network route between hosts.

## Run on the assigned CPU hosts

Use the two approved Linux destinations, each reachable from the control
computer with noninteractive SSH and a verified host key. The commands
below assume SSH aliases `feed-a` and `feed-b`. Substitute the assigned
aliases or `user@host` values. A jump host can be configured in the local
SSH client. Both machines need Python 3.9+ and a writable temporary
directory that permits executing binaries. Use `--arch arm64` if both
Linux machines are ARM64. The default is amd64.

```sh
python3 -B run_cross_machine.py --primary feed-a --replica feed-b \
  --output ../two-host-01
```

* A runs the client, coordinator and three primaries on loopback.
  B runs the healthy shard 2 replica. A contacts B directly over HTTP.
  SSH carries setup and results. It does not carry the feed traffic.
* B binds its private IPv4 address from the SSH connection and an ephemeral
  port. If needed, add `--replica-ip <B-private-IPv4>` and `--port <assigned-port>`.
  Use an approved, isolated network where A can reach this listener. It
  serves synthetic candidates and a read-only counter without authentication.
  Delay control remains on loopback. There is no public-address fallback.
* If staff provide only one login or require a scheduler for CPU nodes, obtain
  the assigned two-node launch method first. Do not run this command twice
  against the same login host. The runner checks distinct Linux boot IDs.
  This distinguishes kernel instances, not the physical hardware behind VMs.
* The controller builds both Go binaries once before opening SSH. It sends
  only the needed binaries and Python modules to private temporary directories.
  It never forwards an SSH agent. No GPU, Git checkout or remote Go compiler
  is used. Expect about two minutes of replay. Keep the controller running.
  On normal exit the workers stop their services and remove their directories.
  A and B have 210 s and 245 s worker time limits, respectively.

## What to check

The fixed case uses seed 5260, uniform placement, shard 2 delayed by 750 ms,
a healthy replica, a 10 ms backup timer, a 500 ms cutoff and a 550 ms budget.
Both policies replay users 1–100 in each of three phases, healthy, delayed
and recovery. Spacing is 15, 550 and 15 ms respectively. The baseline runs
first. No setting changes depend on the observed outcome.

Before timing starts, A checks B's run label, exact shard 2 candidates for
user 1 and request counter. The probe is excluded. The runner checks every
response against an offline ranking, checks actual server counts, and aligns
requests with the [local reference](results/multiseed/raw/5260/uniform/one-backup)
by phase, user, schedule, settings and reference top ten. It stops if no
backup reached B during the fault. A win is not required.

Use a new output directory each time. Only the control computer retains the results.

* **comparison.csv** pairs `archived_local` with `two_host` or `rehearsal`.
  Read the two `all` rows first. Each policy has 300 feeds in the full run.
  A pass requires at least nine reference IDs within 550 ms. Extra RPCs per
  100 feeds count backup dispatches, even if an attempt was canceled.
  The remaining rows cover individual phases. P99 includes all responses.
* **summary.json** contains the mode, settings, reference checksum, full
  replay totals and phase counters. Check `phases.delayed.backup.server_calls[3]`
  for the number B received. It can differ from the number sent.
* **pairs.jsonl** records one paired result per line, including planned and
  actual starts, IDs, timings and backup outcomes. Only a completed
  `two_host` run belongs in the cross-machine evaluation.

The archived full replay passed 210/300 feeds without a backup and 300/300
with one, at 100 extra dispatches over 300 feeds. Those values describe the
historical comparison. A remote run may produce different results.
