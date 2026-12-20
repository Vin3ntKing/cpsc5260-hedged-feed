"""Rescore recorded feeds and check the original shard maps on held-out users."""

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
from statistics import mean, stdev

from layout import UNIFORM, placement
from run_multiseed import CASES, SEEDS
from summarize_multiseed import ARMS, PHASES, write_csv
from verify import check, exhaustive

THRESHOLDS = (8, 9, 10)
BUDGET_MS = 550
COHORTS = {"original": range(1, 101), "heldout": range(101, 201)}
LAYOUTS = ("uniform", "skewed")


def frozen_layouts(raw, seed):
    """The skew comes from users 1–100. Never refit on the evaluation cohort."""
    base = raw / str(seed) / "skewed"
    owners = tuple(json.loads((base / "one-backup/owners.json").read_text()))
    check("identical skew in both replay conditions", owners,
          tuple(json.loads((base / "both-slow/owners.json").read_text())))
    check("original map built from users 1–100", owners, placement("skewed", seed, 100))
    return {"uniform": UNIFORM, "skewed": owners}


def ids(videos):
    return {v["id"] for v in videos}


def offline(seed, layouts):
    """Rank once per user, then omit shard 2 separately under each map."""
    users, reference = [], {}
    for cohort, group in COHORTS.items():
        for user in group:
            ranked = exhaustive(seed, user)
            top = ranked[:10]
            for layout, owners in layouts.items():
                partial = [v for v in ranked if owners[v["id"] - 1] != 2][:10]
                m = sum(owners[v["id"] - 1] == 2 for v in top)
                overlap = len(ids(partial) & ids(top))
                check("overlap after losing shard 2", overlap, 10 - m)
                users.append(dict(seed=seed, cohort=cohort, user=user, layout=layout,
                                  positions_on_2=m, first_on_2=int(top[0] not in partial),
                                  overlap_without_2=overlap,
                                  top10_ids=" ".join(str(v["id"]) for v in top)))
                if cohort == "original":
                    reference[layout, user] = top, partial
    return users, reference


def validate_record(record, top, partial):
    """Check both the deadline-independent ranking and the measured client time."""
    check("offline top ten", record["full"], top)
    missed = record["target_missed"]
    check("contributing shards", record["shards"], [0, 1] if missed else [0, 1, 2])
    check("merged list", record["returned"], partial if missed else top)
    check("overlap by ID", record["overlap"], len(ids(top) & ids(record["returned"])))
    if not math.isfinite(record["elapsed_ms"]) or record["elapsed_ms"] < 0:
        raise ValueError("invalid measured client time")


def read_pairs(folder, seed, layout, equal, reference):
    meta = json.loads((folder / "summary.json").read_text())
    check(str(folder), meta["settings"],
          dict(seed=seed, users=100, layout=layout, delay_replica=equal, target=2,
               hedge_ms=10, cutoff_ms=500, budget_ms=BUDGET_MS))
    groups = defaultdict(list)
    with (folder / "pairs.jsonl").open(encoding="utf-8") as src:
        for line in src:
            pair = json.loads(line)
            delay = pair["run_delay_ms"]
            a, b = (pair[k] for k in ARMS)
            phase, user = a["phase"], a["user"]
            if delay not in (20, 750) or phase not in PHASES or user not in COHORTS["original"]:
                raise ValueError(f"unknown delay, phase or user in {folder}")
            check("layout", pair["layout"], layout)
            injected = delay if phase == "delayed" else 0
            for r in (a, b):
                check("paired replay", (r["seed"], r["user"], r["phase"], r["planned_ms"],
                                        r["delay_ms"], r["target"], r["cutoff_ms"]),
                      (seed, user, phase, a["planned_ms"], injected, 2, 500))
                validate_record(r, *reference[layout, user])
            check("baseline policy", (a["backup_sent"], a["hedge_ms"]), (False, None))
            check("backup policy", (b["hedge_ms"], b["replica_delay_ms"]),
                  (10, injected if equal else 0))
            check("recovered IDs", pair["recovered_ids"],
                  sorted((ids(b["returned"]) - ids(a["returned"])) & ids(a["full"])))
            groups[delay, phase].append(pair)
    for delay in (20, 750):
        for phase in PHASES:
            block = groups[delay, phase]
            check(f"{folder} {delay} {phase}", [p["baseline"]["user"] for p in block],
                  list(COHORTS["original"]))
            # Compare each arm to the original run's prespecified endpoint.
            for arm in ARMS:
                recorded = meta["runs"][str(delay)][phase][arm]
                check("original 9/10 count", sum(passes(p[arm], 9) for p in block),
                      recorded["on_time_ge9"])
                check("extra calls", sum(p[arm]["backup_sent"] for p in block),
                      recorded["backup_sent"])
        groups[delay, "all"] = [p for phase in PHASES for p in groups[delay, phase]]
    return groups


def passes(record, threshold):
    return record["elapsed_ms"] <= BUDGET_MS and record["overlap"] >= threshold


def sensitivity(pairs, threshold):
    outcomes = [(passes(p["baseline"], threshold), passes(p["backup"], threshold))
                for p in pairs]
    base, backup = (sum(x) for x in zip(*outcomes))
    n = len(pairs)
    return dict(n=n, baseline_pass=base, backup_pass=backup,
                new_pass=sum(not a and b for a, b in outcomes),
                lost_pass=sum(a and not b for a, b in outcomes),
                extra_rpc=sum(p["backup"]["backup_sent"] for p in pairs),
                restored_ids=sum(len(p["recovered_ids"]) for p in pairs),
                restored_first=sum(p["baseline"]["full"][0]["id"] in p["recovered_ids"]
                                   for p in pairs),
                baseline_pct=100 * base / n, backup_pct=100 * backup / n,
                gain_pp=100 * (backup - base) / n)


def cohort_metrics(users):
    n = len(users)
    pos = sum(u["positions_on_2"] for u in users)
    first = sum(u["first_on_2"] for u in users)
    result = dict(n=n, positions=pos, first_choices=first,
                  positions_per_feed=pos / n, first_choice_pct=100 * first / n,
                  overlap=mean(u["overlap_without_2"] for u in users))
    for t in THRESHOLDS:
        count = sum(u["overlap_without_2"] >= t for u in users)
        result[f"retain_{t}"] = count
        result[f"retain_{t}_pct"] = 100 * count / n
    return result


def grouped(rows, keys):
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row[k] for k in keys)].append(row)
    for key, group in groups.items():
        yield dict(zip(keys, key)), group


def summarize(rows, keys, counts, measures):
    """Pool raw counts. Average equal-sized seed runs and report sample SD."""
    result = []
    for key, group in grouped(rows, keys):
        check("seed coverage", sorted(r["seed"] for r in group), sorted(SEEDS))
        check("equal denominators", len({r["n"] for r in group}), 1)
        row = dict(**key, seeds=len(group))
        for name in ("n", *counts):
            row[name] = sum(r[name] for r in group)
        for name in measures:
            values = [r[name] for r in group]
            row[name + "_mean"] = mean(values)
            row[name + "_sd"] = stdev(values)
        result.append(row)
    return result


def contrasts(rows, keys, measures):
    """Subtract uniform from skewed *within* each seed before measuring spread."""
    result = []
    for key, group in grouped(rows, keys):
        runs = {(r["seed"], r["layout"]): r for r in group}
        expected = {(s, layout) for s in SEEDS for layout in LAYOUTS}
        if len(runs) != len(group) or set(runs) != expected:
            raise ValueError(f"incomplete or duplicate layout pairs for {key}")
        for name in measures:
            diffs = [runs[s, "skewed"][name] - runs[s, "uniform"][name] for s in SEEDS]
            result.append(dict(**key, metric=name,
                               **{f"seed_{s}": v for s, v in zip(SEEDS, diffs)},
                               mean=mean(diffs), sample_sd=stdev(diffs)))
    return result


def analyze(raw):
    users, runs = [], []
    for seed in SEEDS:
        offline_rows, reference = offline(seed, frozen_layouts(raw, seed))
        users.extend(offline_rows)
        for layout, fault in CASES:
            folder = raw / str(seed) / layout / fault
            blocks = read_pairs(folder, seed, layout, fault == "both-slow", reference)
            for (delay, phase), pairs in blocks.items():
                for t in THRESHOLDS:
                    runs.append(dict(seed=seed, layout=layout,
                                     replica="equal" if fault == "both-slow" else "healthy",
                                     primary_ms=delay, phase=phase, threshold=t,
                                     **sensitivity(pairs, t)))

    cohorts = [dict(**key, **cohort_metrics(group))
               for key, group in grouped(users, ("seed", "cohort", "layout"))]
    trial_keys = ("replica", "primary_ms", "phase", "threshold")
    cohort_measures = ("positions_per_feed", "first_choice_pct", "overlap",
                       "retain_8_pct", "retain_9_pct", "retain_10_pct")
    return {
        "thresholds_by_seed": runs,
        "thresholds": summarize(runs, ("layout", *trial_keys),
                                ("baseline_pass", "backup_pass", "new_pass", "lost_pass",
                                 "extra_rpc", "restored_ids", "restored_first"),
                                ("baseline_pct", "backup_pct", "gain_pp")),
        "threshold_gaps": contrasts(runs, trial_keys, ("gain_pp",)),
        "users": users,
        "cohorts_by_seed": cohorts,
        "cohorts": summarize(cohorts, ("cohort", "layout"),
                            ("positions", "first_choices", "retain_8", "retain_9", "retain_10"),
                            cohort_measures),
        "cohort_gaps": contrasts(cohorts, ("cohort",), cohort_measures),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=Path("results/multiseed/raw"))
    parser.add_argument("--output", type=Path, default=Path("results/robustness"))
    args = parser.parse_args()
    results = analyze(args.raw)
    args.output.mkdir(exist_ok=True, parents=True)
    for name, rows in results.items():
        write_csv(args.output / (name + ".csv"), rows)
    pairs = sum(r["n"] for r in results["thresholds"] if r["phase"] == "all" and r["threshold"] == 9)
    print(f"Checked {pairs:,} recorded pairs. Scored {len(results['users']):,} "
          f"offline user/layout combinations. Wrote {len(results)} CSVs to {args.output}.")


if __name__ == "__main__":
    main()
