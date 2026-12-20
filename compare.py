"""Replay the two shard-2 delays with and without one backup."""

import argparse
import json
from pathlib import Path
from statistics import mean, median
from time import monotonic_ns, sleep

from layout import HOT_COUNT, UNIFORM, placement
from slow_shard import measure, reference, set_delay
from verify import check, cluster


def phase_delays(target, delay, hedge_ms, delay_replica):
    """Physical server order is primary 0, 1, 2, then the optional copy of 2."""
    delays = [0, 0, 0]
    delays[target] = delay
    if hedge_ms is not None:
        delays.append(delay if delay_replica else 0)
    return delays


def replay(args, rankings, delay_ms, hedge_ms, owners, *, binaries=None, replica=None):
    """Use the same phase-relative arrival schedule for both policies."""
    phases = {}
    remote = replica if hedge_ms is not None else None
    if remote is not None and args.delay_replica:
        raise ValueError("external replica must stay healthy")

    def snapshot(servers, delays):
        # The remote copy exposes a read-only counter. Never send it a PUT.
        return [remote.count() if remote is not None and i == 3 else set_delay(url, ms)
                for i, (url, ms) in enumerate(zip(servers, delays))]

    with cluster(args.seed, cutoff_ms=args.cutoff_ms, hedge_ms=hedge_ms,
                 count_all=True, owners=owners, binaries=binaries,
                 replica_url=remote.url if remote is not None else None) as (servers, coordinator):
        for phase, delay in [("healthy", 0), ("delayed", delay_ms), ("recovery", 0)]:
            delays = phase_delays(args.target, delay, hedge_ms, args.delay_replica)
            check("server count", len(servers), len(delays))
            # Each PUT acknowledges the applied delay before we start the phase.
            before = snapshot(servers, delays)
            replica_delay = delays[3] if hedge_ms is not None else None
            spacing = min(delay + 20, args.cutoff_ms + 50) if delay else 15
            rows = []
            origin = monotonic_ns()
            for i, ranking in enumerate(rankings):
                planned = i * spacing
                wait = planned / 1000 - (monotonic_ns() - origin) / 1e9
                if wait > 0:
                    sleep(wait)
                rows.append(measure(coordinator, args, phase, delay, i + 1, ranking,
                                    hedge_ms=hedge_ms, replica_delay_ms=replica_delay,
                                    timing=(origin, planned)))
            after = snapshot(servers, [0] * len(servers))
            calls = [end - start for start, end in zip(before, after)]
            check("primary RPC counts", calls[:3], [len(rows)] * 3)
            sent = sum(r["backup_sent"] for r in rows)
            won = sum(r["backup_won"] for r in rows)
            if not won <= sum(calls[3:]) <= sent:
                raise AssertionError("unexpected replica calls")
            phases[phase] = rows, calls
            print(f"delay={delay_ms} hedge={hedge_ms} {phase} n={len(rows)} "
                  f"delays={delays} calls={calls} backup_wins={won}",
                  flush=True)
    return phases


def metrics(rows, calls, budget_ms):
    times = sorted(r["elapsed_ms"] for r in rows)
    sent = sum(r["backup_sent"] for r in rows)
    return {
        "server_calls": calls,
        "replica_delay_ms": rows[0]["replica_delay_ms"],
        "target_missed": sum(r["target_missed"] for r in rows),
        "backup_sent": sent,
        "backup_won": sum(r["backup_won"] for r in rows),
        "extra_rpc_per_100": 100 * sent / len(rows),
        "median_ms": median(times),
        "p99_ms": times[(99 * len(times) - 1) // 100],
        "over_budget": sum(t > budget_ms for t in times),
        "mean_overlap": mean(r["overlap"] for r in rows),
        "exact": sum(r["overlap"] == 10 for r in rows),
        "top1_missing": sum(any(m["rank"] == 1 for m in r["missing"]) for r in rows),
        "on_time_ge9": sum(r["elapsed_ms"] <= budget_ms and r["overlap"] >= 9 for r in rows),
    }


def compare(args, delay_ms, rankings, owners, out, *, binaries=None, replica=None):
    baseline = replay(args, rankings, delay_ms, None, owners, binaries=binaries)
    backup = replay(args, rankings, delay_ms, args.hedge_ms, owners, binaries=binaries,
                    replica=replica)
    summary = {}
    for phase, (original, calls) in baseline.items():
        other, extra_calls = backup[phase]
        recovered = lost = top1 = 0
        for a, b in zip(original, other):
            for key in ("user", "seed", "phase", "delay_ms", "planned_ms", "full"):
                check(key, a[key], b[key])
            # Count recovered (user, video) pairs, even if the two lists
            # have the same overlap but differ in which items they omit.
            missing = {v["id"] for v in a["missing"]}
            still_missing = {v["id"] for v in b["missing"]}
            restored = sorted(missing - still_missing)
            recovered += len(restored)
            top1 += a["full"][0]["id"] in restored
            lost += len(still_missing - missing)
            pair = {"run_delay_ms": delay_ms, "layout": args.layout, "baseline": a, "backup": b,
                    "recovered_ids": restored}
            print(json.dumps(pair, separators=(",", ":")), file=out)
        summary[phase] = {
            "n": len(original), "recovered": recovered, "recovered_top1": top1,
            "newly_missing": lost, "baseline": metrics(original, calls, args.budget_ms),
            "backup": metrics(other, extra_calls, args.budget_ms),
        }
        print(phase, json.dumps(summary[phase]), flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=5260)
    parser.add_argument("--users", type=int, default=100)
    parser.add_argument("--layout", choices=("uniform", "skewed"), default="uniform",
                        help="place the highest peak-score videos on shard 2 with skewed")
    parser.add_argument("--hedge-ms", type=int, default=10)
    parser.add_argument("--delay-replica", action="store_true",
                        help="apply the same delay to shard 2 and its replica during injection")
    parser.add_argument("--cutoff-ms", type=int, default=500)
    parser.add_argument("--budget-ms", type=int, default=550,
                        help="client completion budget for scoring, in milliseconds")
    parser.add_argument("--output", type=Path, required=True, help="new results directory")
    parser.set_defaults(target=2)
    args = parser.parse_args()
    if args.users < 1 or not 0 <= args.seed < 2**64:
        parser.error("users must be positive and seed must fit uint64")
    if not 0 < args.hedge_ms < args.cutoff_ms < args.budget_ms:
        parser.error("expected 0 < hedge-ms < cutoff-ms < budget-ms")
    if args.output.exists():
        parser.error("choose a new results directory")
    owners = placement(args.layout, args.seed, args.users)
    rankings = [reference(args.seed, u, args.target, owners) for u in range(1, args.users + 1)]
    slots = [owners[v["id"] - 1] for full, _ in rankings for v in full]
    catalog = {
        "videos_per_shard": [owners.count(i) for i in range(3)],
        "top10_slots_per_shard": [slots.count(i) for i in range(3)],
        "swaps": sum(a != b for a, b in zip(owners, UNIFORM)) // 2,
        "hot_count": HOT_COUNT if args.layout == "skewed" else 0,
    }
    print("catalog", catalog, flush=True)
    args.output.mkdir(parents=True)
    if args.layout == "skewed":
        (args.output / "owners.json").write_text(json.dumps(owners) + "\n", encoding="utf-8")
    settings = {key: value for key, value in vars(args).items() if key != "output"}
    with (args.output / "pairs.jsonl").open("x", encoding="utf-8") as out:
        runs = {delay: compare(args, delay, rankings, owners, out) for delay in (20, 750)}
    with (args.output / "summary.json").open("x", encoding="utf-8") as out:
        print(json.dumps({"settings": settings, "catalog": catalog, "runs": runs}, indent=2), file=out)


if __name__ == "__main__":
    main()
