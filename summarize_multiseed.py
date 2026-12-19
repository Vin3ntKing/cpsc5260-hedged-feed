"""Fold the recorded user pairs into per-seed and across-seed CSVs."""

import argparse
import csv
from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import mean, median, stdev

from layout import placement
from run_multiseed import CASES, SEEDS

PHASES = ("healthy", "delayed", "recovery")
ARMS = ("baseline", "backup")
KEYS = ("layout", "replica", "primary_ms", "phase")


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: round(v, 8) if isinstance(v, float) else v
                             for k, v in row.items()})


def stats(values):
    return dict(mean=mean(values), sample_sd=stdev(values), minimum=min(values), maximum=max(values))


def policy_metrics(rows):
    n = len(rows)
    times = sorted(r["elapsed_ms"] for r in rows)
    return dict(
        on_time_ge9_pct=100 * sum(r["elapsed_ms"] <= 550 and r["overlap"] >= 9 for r in rows) / n,
        overlap=mean(r["overlap"] for r in rows),
        exact_pct=100 * sum(r["overlap"] == 10 for r in rows) / n,
        top1_missing_pct=100 * sum(r["full"][0] not in r["returned"] for r in rows) / n,
        over_budget_pct=100 * sum(t > 550 for t in times) / n,
        target_missed_pct=100 * sum(r["target_missed"] for r in rows) / n,
        median_ms=median(times),
        p99_ms=times[(99 * n - 1) // 100],
        extra_rpc_per_100=100 * sum(r["backup_sent"] for r in rows) / n,
        replica_wins_per_100=100 * sum(r["backup_won"] for r in rows) / n,
    )


def paired_metrics(pairs):
    a, b = [policy_metrics([p[arm] for p in pairs]) for arm in ARMS]
    scale = 100 / len(pairs)
    return {**{"baseline_" + k: v for k, v in a.items()},
            **{"backup_" + k: v for k, v in b.items()},
            "coverage_gain_pp": b["on_time_ge9_pct"] - a["on_time_ge9_pct"],
            "overlap_gain": b["overlap"] - a["overlap"],
            "p99_saved_ms": a["p99_ms"] - b["p99_ms"],
            "restored_slots_per_100": scale * sum(len(p["recovered_ids"]) for p in pairs),
            "restored_top1_per_100": scale * sum(p["baseline"]["full"][0]["id"] in
                                                 p["recovered_ids"] for p in pairs),
            "newly_lost_slots_per_100": scale * sum(
                len({v["id"] for v in p["backup"]["missing"]} -
                    {v["id"] for v in p["baseline"]["missing"]}) for p in pairs)}


def collect(raw):
    runs, catalogs = [], {}
    for seed in SEEDS:
        reference = None
        for layout, fault in CASES:
            folder = raw / str(seed) / layout / fault
            meta = json.loads((folder / "summary.json").read_text())
            expected = dict(seed=seed, users=100, layout=layout, delay_replica=fault == "both-slow",
                            target=2, hedge_ms=10, cutoff_ms=500, budget_ms=550)
            if meta["settings"] != expected:
                raise ValueError(f"unexpected settings in {folder}")
            pairs = [json.loads(line) for line in (folder / "pairs.jsonl").read_text().splitlines()]
            if len(pairs) != 600:
                raise ValueError(f"incomplete replay in {folder}")
            owners = placement(layout, seed, 100)
            if layout == "skewed" and list(owners) != json.loads((folder / "owners.json").read_text()):
                raise ValueError(f"wrong placement in {folder}")
            # Count each user's reference ranking only once.
            if reference is None:
                reference = [p["baseline"]["full"] for p in pairs[:100]]
            for pair in pairs:
                for arm in ARMS:
                    row = pair[arm]
                    if (pair["layout"] != layout or row["seed"] != seed or
                            not 1 <= row["user"] <= 100 or
                            row["full"] != reference[row["user"] - 1]):
                        raise ValueError(f"unmatched user or reference ranking in {folder}")
            counts = Counter(owners[v["id"] - 1] for rank in reference for v in rank)
            if [counts[i] for i in range(3)] != meta["catalog"]["top10_slots_per_shard"]:
                raise ValueError(f"inconsistent placement in {folder}")
            freq = Counter(sum(owners[v["id"] - 1] == 2 for v in rank) for rank in reference)
            firsts = sum(owners[r[0]["id"] - 1] == 2 for r in reference)
            catalog = dict(seed=seed, layout=layout, shard0=counts[0], shard1=counts[1],
                           shard2=counts[2], top1_on_shard2=firsts,
                           **{f"users_with_{i}_on_shard2": freq[i] for i in range(11)})
            if catalogs.setdefault((seed, layout), catalog) != catalog:
                raise ValueError(f"placement changed between faults in {folder}")
            replica = "healthy" if fault == "one-backup" else "equal"
            for delay in (20, 750):
                group = [p for p in pairs if p["run_delay_ms"] == delay]
                for phase in (*PHASES, "all"):
                    block = [p for p in group if phase == "all" or p["baseline"]["phase"] == phase]
                    phases = PHASES if phase == "all" else [phase]
                    for arm in ARMS:
                        actual = [(p[arm]["phase"], p[arm]["user"]) for p in block]
                        if actual != [(ph, u) for ph in phases for u in range(1, 101)]:
                            raise ValueError(f"unpaired rows in {folder} {delay} {phase}")
                    runs.append(dict(seed=seed, layout=layout, replica=replica,
                                     primary_ms=delay, phase=phase,
                                     n_per_policy=len(block), **paired_metrics(block)))
    return runs, list(catalogs.values())


def aggregate(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[tuple(r[k] for k in KEYS)].append(r)
    result = []
    for key, samples in groups.items():
        if sorted(s["seed"] for s in samples) != sorted(SEEDS):
            raise ValueError(f"incomplete seeds for {key}")
        for k in samples[0]:
            if k not in (*KEYS, "seed", "n_per_policy"):
                result.append(dict(zip(KEYS, key), metric=k, seeds=len(samples),
                                   n_per_policy_per_seed=samples[0]["n_per_policy"],
                                   **stats([s[k] for s in samples])))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="directory containing raw/")
    root = parser.parse_args().root
    runs, catalogs = collect(root / "raw")
    summary = aggregate(runs)
    write_csv(root / "by_seed.csv", runs)
    write_csv(root / "summary.csv", summary)
    write_csv(root / "placement.csv", catalogs)
    print(f"{len(runs)} paired conditions including whole runs, {len(catalogs)} placements")


if __name__ == "__main__":
    main()
