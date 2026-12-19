"""Run the 12 local comparisons. Each seed uses separate Go processes."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
from time import sleep

ROOT = Path(__file__).resolve().parent
SEEDS = (5260, 42, 2026)
CASES = (("uniform", "one-backup"), ("uniform", "both-slow"),
         ("skewed", "one-backup"), ("skewed", "both-slow"))


def run_seed(index, output, stagger):
    seed = SEEDS[index]
    sleep(index * stagger)
    # Rotate the starting condition across seeds to vary its time in the run.
    for layout, fault in CASES[index:] + CASES[:index]:
        dest = output / str(seed) / layout / fault
        label = f"{seed}/{layout}/{fault}"
        cmd = [sys.executable, "-B", "-u", "compare.py", "--seed", str(seed),
               "--layout", layout, "--users", "100", "--hedge-ms", "10",
               "--cutoff-ms", "500", "--budget-ms", "550", "--output", str(dest)]
        if fault == "both-slow":
            cmd.append("--delay-replica")
        print(f"Starting {label}", flush=True)
        with subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, text=True) as proc:
            for line in proc.stdout:
                if line.startswith(("delay=", "catalog ")):
                    print(label, line.strip(), flush=True)
            if proc.wait():
                raise subprocess.CalledProcessError(proc.returncode, cmd)
        print(f"Finished {label}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="fresh raw data directory")
    parser.add_argument("--serial", action="store_true", help="run only one seed at a time")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    with ThreadPoolExecutor(max_workers=1 if args.serial else len(SEEDS)) as pool:
        futures = [pool.submit(run_seed, i, output, 0 if args.serial else 18)
                   for i in range(len(SEEDS))]
        for future in futures:
            future.result()


if __name__ == "__main__":
    main()
