"""Replay the same users before, during and after a delay on one shard."""

import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import mean, median
from time import monotonic_ns
from urllib.request import Request

from layout import UNIFORM
from verify import check, cluster, exhaustive, request


def reference(seed, user, target, owners=UNIFORM):
    full = exhaustive(seed, user)
    available = [v for v in full if owners[v["id"] - 1] != target]
    return full[:10], available[:10]


def set_delay(shard, ms):
    state = request(Request(f"{shard}/delay?ms={ms}", method="PUT"))
    check("applied delay", state["delay_ms"], ms)
    return state["requests"]


def measure(coordinator, args, phase, delay, user, ranking, *, hedge_ms=None,
            replica_delay_ms=0, timing=None):
    full, partial = ranking
    start = monotonic_ns()
    result = request(f"{coordinator}/feed?user={user}", timeout=5 + args.cutoff_ms / 1000)
    elapsed = (monotonic_ns() - start) / 1e6

    label = f"{phase} user={user}"
    late = args.target not in result["shards"]
    sent = result.get("backup_sent", False)
    won = result.get("backup_won", False)
    if (sent and hedge_ms is None) or (won and (not sent or late)):
        raise AssertionError(f"{label}: inconsistent backup outcome")
    if won and hedge_ms + replica_delay_ms >= args.cutoff_ms:
        raise AssertionError(f"{label}: replica could not have met the cutoff")
    if late:
        if delay == 0 or elapsed < args.cutoff_ms:
            raise AssertionError(f"{label}: unexpected shard loss at {elapsed:.3f} ms")
        check(label, result["shards"], [i for i in range(3) if i != args.target])
        check(label, result["videos"], partial)
    else:
        check(label, result["shards"], [0, 1, 2])
        check(label, result["videos"], full)
        if delay >= args.cutoff_ms and not won:
            raise AssertionError(f"{label}: delayed shard unexpectedly made cutoff")

    returned = {v["id"] for v in result["videos"]}
    missing = [dict(rank=i, **v) for i, v in enumerate(full, 1) if v["id"] not in returned]
    row = {
        "phase": phase, "seed": args.seed, "user": user, "target": args.target,
        "cutoff_ms": args.cutoff_ms, "delay_ms": delay, "elapsed_ms": round(elapsed, 3),
        "shards": result["shards"], "target_missed": late, "overlap": 10 - len(missing),
        "missing": missing, "full": full, "returned": result["videos"],
    }
    if timing is not None:
        origin, planned_ms = timing
        row.update(planned_ms=planned_ms, started_ms=round((start - origin) / 1e6, 3),
                   backup_sent=sent, backup_won=won, hedge_ms=hedge_ms,
                   replica_delay_ms=replica_delay_ms)
    return row


def summarize(rows):
    losses = [len(row["missing"]) for row in rows]
    top1 = sum(any(v["rank"] == 1 for v in row["missing"]) for row in rows)
    print(
        f"{rows[0]['phase']} n={len(rows)} "
        f"target_missed={sum(row['target_missed'] for row in rows)} "
        f"mean_lost={mean(losses):.2f} top1_lost={top1} "
        f"overlap_ge9={sum(n <= 1 for n in losses)} "
        f"median_ms={median(row['elapsed_ms'] for row in rows):.2f} "
        f"loss_histogram={dict(sorted(Counter(losses).items()))}",
        flush=True,
    )


def run(args):
    rankings = [reference(args.seed, u, args.target) for u in range(1, args.users + 1)]
    records = []
    with cluster(args.seed, delay_shard=args.target, cutoff_ms=args.cutoff_ms) as (shards, coord):
        target = shards[args.target]
        for phase, delay in [("healthy", 0), ("delayed", args.delay_ms), ("recovery", 0)]:
            before = set_delay(target, delay)
            rows = [measure(coord, args, phase, delay, u, rank)
                    for u, rank in enumerate(rankings, 1)]
            after = set_delay(target, 0)
            check(f"{phase} target RPC count", after - before, args.users)
            summarize(rows)
            records.extend(rows)
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=5260)
    parser.add_argument("--users", type=int, default=100)
    parser.add_argument("--target", type=int, choices=range(3), default=2)
    parser.add_argument("--cutoff-ms", type=int, default=500)
    parser.add_argument("--delay-ms", type=int, default=750)
    parser.add_argument("--output", type=Path, help="new JSONL file for per-request results")
    args = parser.parse_args()
    if args.users < 1 or not 0 <= args.seed < 2**64:
        parser.error("users must be positive and seed must fit uint64")
    if not 0 < args.delay_ms < 2**32 or not 0 < args.cutoff_ms < 2**32:
        parser.error("delay-ms and cutoff-ms must be positive 32-bit integers")
    if args.output and args.output.exists():
        parser.error("choose a new output file")

    records = run(args)
    if args.output:
        with args.output.open("x", encoding="utf-8") as out:
            for row in records:
                print(json.dumps(row), file=out)


if __name__ == "__main__":
    main()
