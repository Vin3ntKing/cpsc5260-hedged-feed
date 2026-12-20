"""Verify a near-deadline replay and rebuild its CSV independently of serving code."""

import argparse
from pathlib import Path
from statistics import mean, median
import csv
import hashlib
import json
import math
from io import StringIO

PHASES = ["healthy", "delayed", "recovery"]
ARMS = ["baseline", "backup"]


def catalog(user):
    """Score all 3,000 IDs and also rank the subset owned by shards 0 and 1."""

    def score(i):
        key = f"5260:{user}:{i}".encode("ascii")
        return int.from_bytes(hashlib.sha256(key).digest()[:2], "big") >> 4

    ranked = sorted(((score(i), i) for i in range(1, 3001)), key=lambda v: (-v[0], v[1]))
    full = [dict(id=i, score=s) for s, i in ranked[:10]]
    partial = [dict(id=i, score=s) for s, i in ranked if i % 3][:10]
    return full, partial


def metrics(rows):
    latency = sorted(r["elapsed_ms"] for r in rows)
    assert len(rows) == 100
    sends = sum(r["backup_sent"] for r in rows)
    return dict(
        target_missed=sum(r["target_missed"] for r in rows),
        on_time_ge9=sum(r["elapsed_ms"] <= 550 and r["overlap"] >= 9 for r in rows),
        over_budget=sum(ms > 550 for ms in latency),
        mean_overlap=round(mean(r["overlap"] for r in rows), 2),
        exact=sum(r["overlap"] == 10 for r in rows),
        top1_missing=sum(r["full"][0] not in r["returned"] for r in rows),
        median_ms=median(latency),
        p99_ms=latency[math.ceil(0.99 * len(rows)) - 1],
        backup_sent=sends,
        backup_won=sum(r["backup_won"] for r in rows),
    )


def verify(path, references):
    info = json.loads((path / "summary.json").read_text())
    d = int(path.name)
    assert info["delay_ms"] == d
    assert info["arm_start_offset_s"] == 0.25
    assert set(info["phases"]) == set(PHASES)
    assert info["settings"] == dict(
        seed=5260,
        users=100,
        layout="uniform",
        target=2,
        cutoff_ms=500,
        hedge_ms=10,
        budget_ms=550,
        delay_replica=False,
    )
    pairs = [json.loads(s) for s in (path / "pairs.jsonl").read_text().splitlines()]
    assert len(pairs) == 300
    for k, phase in enumerate(PHASES):
        rows = pairs[100 * k : 100 * (k + 1)]
        recorded = info["phases"][phase]
        assert recorded["n"] == 100
        delay = d if phase == "delayed" else 0
        spacing = min(delay + 20, 550) if delay else 15
        for u, p in enumerate(rows, 1):
            assert (p["layout"], p["run_delay_ms"]) == ("uniform", d)
            full, partial = references[u]
            missed = {}
            for arm in ARMS:
                r = p[arm]
                assert (r["seed"], r["user"], r["phase"], r["delay_ms"]) == (5260, u, phase, delay)
                assert (r["target"], r["cutoff_ms"]) == (2, 500)
                assert r["planned_ms"] == (u - 1) * spacing
                assert (r["hedge_ms"], r["replica_delay_ms"]) == (
                    (10, 0) if arm == "backup" else (None, None)
                )
                assert r["shards"] in ([0, 1, 2], [0, 1])
                assert r["target_missed"] == (2 not in r["shards"])
                assert not r["target_missed"] or r["elapsed_ms"] >= 500
                assert not r["backup_won"] or (r["backup_sent"] and not r["target_missed"])
                assert r["full"] == full
                assert r["returned"] == (partial if r["target_missed"] else full)
                missing = [
                    dict(rank=i, **v) for i, v in enumerate(full, 1) if v not in r["returned"]
                ]
                missed[arm] = {v["id"] for v in missing}
                assert missing == r["missing"] and r["overlap"] == 10 - len(missing)
            assert p["recovered_ids"] == sorted(missed["baseline"] - missed["backup"])
        line = dict(delay_ms=d, phase=phase, requests_per_arm=len(rows))
        for arm in ARMS:
            a = [p[arm] for p in rows]
            m = metrics(a)
            for key, num in m.items():
                assert recorded[arm][key] == num, (d, arm, phase, key, num)
                if key not in ("backup_sent", "backup_won"):
                    line[f"{arm}_{key}"] = round(num, 4) if isinstance(num, float) else num
            calls = recorded[arm]["server_calls"]
            assert calls[:3] == [100, 100, 100]
            assert recorded[arm]["extra_rpc_per_100"] == m["backup_sent"]
            assert recorded[arm]["replica_delay_ms"] == a[0]["replica_delay_ms"]
            if arm == "backup":
                # A canceled attempt may never arrive at the replica.
                assert len(calls) == 4 and m["backup_won"] <= calls[3] <= m["backup_sent"]
                line["extra_rpc_per_100"] = m["backup_sent"]
                line["replica_wins"] = m["backup_won"]
            else:
                assert len(calls) == 3
                assert m["backup_sent"] == m["backup_won"] == 0
            line[f"{arm}_accepted_over_500ms"] = sum(
                not r["target_missed"] and r["elapsed_ms"] > 500 for r in a
            )
            line[f"{arm}_max_start_error_ms"] = round(
                max(abs(r["started_ms"] - r["planned_ms"]) for r in a), 3
            )
        line["gain_pp"] = line["backup_on_time_ge9"] - line["baseline_on_time_ge9"]
        line["recovered_slots"] = sum(len(p["recovered_ids"]) for p in rows)
        line["improved_pages"] = sum(
            p["backup"]["overlap"] > p["baseline"]["overlap"] for p in rows
        )
        line["p99_saved_ms"] = round(line["baseline_p99_ms"] - line["backup_p99_ms"], 3)
        line["missed_but_passed"] = sum(
            p["baseline"]["target_missed"]
            and p["baseline"]["overlap"] >= 9
            and p["baseline"]["elapsed_ms"] <= 550
            for p in rows
        )
        yield line


def analyze(root):
    if not __debug__:
        raise ValueError("run without -O, checks must stay enabled")
    paths = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: int(p.name))
    if not paths:
        raise ValueError("no completed delay levels")
    references = {u: catalog(u) for u in range(1, 101)}
    return [line for p in paths for line in verify(p, references)]


def comparison_csv(data):
    buf = StringIO()
    out = csv.DictWriter(buf, fieldnames=list(data[0]), lineterminator="\n")
    out.writeheader()
    out.writerows(data)
    return buf.getvalue().encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path, help="directory of raw per-delay measurements")
    parser.add_argument(
        "--check", action="store_true", help="verify the adjacent comparison.csv without writing"
    )
    args = parser.parse_args()
    data = analyze(args.raw)
    result = comparison_csv(data)
    dest = args.raw.parent / "comparison.csv"
    if args.check:
        if result != dest.read_bytes():
            parser.error(f"recomputed measurements differ from {dest}")
    else:
        with dest.open("xb") as f:
            f.write(result)
    print(
        "delay miss base_pass hedged_pass gain base_overlap hedge_overlap p99_base p99_hedge rpc won slots accepted_over_500"
    )
    for r in data:
        if r["phase"] == "delayed":
            print(
                *(
                    r[col]
                    for col in (
                        "delay_ms",
                        "baseline_target_missed",
                        "baseline_on_time_ge9",
                        "backup_on_time_ge9",
                        "gain_pp",
                        "baseline_mean_overlap",
                        "backup_mean_overlap",
                        "baseline_p99_ms",
                        "backup_p99_ms",
                        "extra_rpc_per_100",
                        "replica_wins",
                        "recovered_slots",
                        "baseline_accepted_over_500ms",
                    )
                )
            )
    pairs = sum(r["requests_per_arm"] for r in data)
    print(f"Audited {2*pairs} responses, {pairs} pairs, {len(data)//len(PHASES)} conditions.")


if __name__ == "__main__":
    main()
