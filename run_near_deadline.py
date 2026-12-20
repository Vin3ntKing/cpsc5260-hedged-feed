"""Local near-cutoff exploration. Reuse the actual Go services and compare.replay."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import subprocess
from tempfile import TemporaryDirectory
import time

import compare
from layout import placement
from slow_shard import reference
from verify import ROOT, check

# Preserve the actual order of the initial sweep.
DELAYS = [498, 490, 499, 495, 500, 497, 496]
OFFSET_S = 0.25
SETTINGS = dict(
    seed=5260,
    users=100,
    layout="uniform",
    target=2,
    cutoff_ms=500,
    hedge_ms=10,
    budget_ms=550,
    delay_replica=False,
)


def run(output, delays, binaries):
    if output.exists():
        raise FileExistsError(f"choose a fresh output directory: {output}")
    if len(set(delays)) != len(delays) or not all(0 < d < 2**32 for d in delays):
        raise ValueError("delays must be distinct positive uint32 values")
    args = argparse.Namespace(**SETTINGS)
    owners = placement(args.layout, args.seed, args.users)
    ranks = [reference(args.seed, u, args.target, owners) for u in range(1, args.users + 1)]
    output.mkdir(parents=True)

    for delay in delays:
        print(f"Starting {delay} ms", flush=True)
        started = datetime.now(timezone.utc).isoformat()

        def arm(hedge):
            return compare.replay(args, ranks, delay, hedge, owners, binaries=binaries)

        # Two disjoint sets of Go processes on loopback. Offset startup by about
        # half a delayed-phase interval so the clients rarely issue RPCs together.
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(arm, None)
            time.sleep(OFFSET_S)
            b = pool.submit(arm, args.hedge_ms)
            original, backup = a.result(), b.result()

        record = dict(
            settings=SETTINGS,
            started_utc=started,
            machine=platform.machine(),
            os=platform.system(),
            arm_start_offset_s=OFFSET_S,
            delay_ms=delay,
            phases={},
        )
        path = output / str(delay)
        path.mkdir(parents=True)
        with (path / "pairs.jsonl").open("x") as f:
            for phase, (rows, calls) in original.items():
                other, extra = backup[phase]
                check("pair count", (len(rows), len(other)), (args.users, args.users))
                for left, right in zip(rows, other):
                    for key in ("user", "seed", "phase", "delay_ms", "planned_ms", "full"):
                        check(key, left[key], right[key])
                    restored = {v["id"] for v in left["missing"]} - {
                        v["id"] for v in right["missing"]
                    }
                    pair = dict(
                        run_delay_ms=delay,
                        layout=args.layout,
                        baseline=left,
                        backup=right,
                        recovered_ids=sorted(restored),
                    )
                    print(json.dumps(pair, separators=(",", ":")), file=f)
                record["phases"][phase] = dict(
                    n=len(rows),
                    baseline=compare.metrics(rows, calls, args.budget_ms),
                    backup=compare.metrics(other, extra, args.budget_ms),
                )
        (path / "summary.json").write_text(json.dumps(record, indent=2) + "\n")
        print(f"Done {delay} ms", record["phases"]["delayed"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", required=True, type=Path, help="new raw data directory")
    p.add_argument(
        "--delays",
        type=int,
        nargs="+",
        default=DELAYS,
        help="primary delays in ms, in replay order (repeat: 497 498)",
    )
    p.add_argument("--binaries", type=Path, help="directory of prebuilt shard and coordinator")
    cli = p.parse_args()
    if cli.binaries:
        run(cli.output, cli.delays, cli.binaries.resolve())
    else:
        with TemporaryDirectory() as build:
            subprocess.run(
                ["go", "build", "-buildvcs=false", "-o", build, "./cmd/shard", "./cmd/coordinator"],
                cwd=ROOT,
                check=True,
            )
            run(cli.output, cli.delays, Path(build))
