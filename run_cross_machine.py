"""Replay the 750 ms fault on two CPU hosts, or rehearse both roles locally."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import shlex
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import zipfile

from cross_worker import FAULT_MS, PREFIX, SETTINGS, private_ip
from summarize_multiseed import ARMS, PHASES, paired_metrics, write_csv
from verify import ROOT, check

REFERENCE = ROOT / "results/multiseed/raw/5260/uniform/one-backup"
# One private temporary directory per role. No remote checkout, credentials,
# persistent installation, or shared filesystem required.
STAGE = """
import io, json, os, signal, sys, tempfile, zipfile
signal.alarm(40)
cfg = json.loads(sys.stdin.buffer.readline())
data = sys.stdin.buffer.read(cfg["size"])
with tempfile.TemporaryDirectory(prefix="feed-") as tmp:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(tmp)
        for name in ("shard", "coordinator"):
            if name in z.namelist():
                os.chmod(os.path.join(tmp, name), 0o700)
    sys.path.insert(0, tmp)
    from cross_worker import run
    run(cfg)
"""


def command(target):
    worker = ["python3", "-IBu", "-c", STAGE]
    if target is None:
        return [sys.executable, *worker[1:]]
    return ["ssh", "-T", "-a", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ClearAllForwardings=yes", "-o", "ConnectTimeout=10",
            "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=2",
            "--", target, shlex.join(worker)]


def package(directory, role):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        z.write(directory / "shard", "shard")
        files = ["cross_worker.py", "verify.py", "layout.py"]
        if role == "A":
            z.write(directory / "coordinator", "coordinator")
            files.extend(["compare.py", "slow_shard.py"])
        for name in files:
            z.write(ROOT / name, name)
    return stream.getvalue()


def payload(bundle, **config):
    header = json.dumps(dict(config, size=len(bundle))) + "\n"
    return header.encode() + bundle


def receive(stream):
    for line in stream:
        if line.startswith(PREFIX.encode()):
            return json.loads(line[len(PREFIX):])
    raise RuntimeError("worker did not respond, check SSH and worker logs")


def stop_worker(proc):
    # Give a local worker time to reap its Go children on interruption.
    proc.terminate()
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def start_replica(proc, data):
    def timeout(signum, frame):
        raise TimeoutError("B did not start in 40 seconds")

    previous = signal.signal(signal.SIGALRM, timeout)
    signal.alarm(40)
    try:
        proc.stdin.write(data)
        proc.stdin.flush()
        return receive(proc.stdout)
    except BaseException:
        stop_worker(proc)
        raise
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


@contextmanager
def replica_process(cmd, data):
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        endpoint = start_replica(proc, data)
        try:
            yield endpoint
        finally:
            try:
                proc.stdin.close()
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                stop_worker(proc)
                raise
        if proc.returncode:
            raise RuntimeError(f"B exited with code {proc.returncode}")


def run_primary(cmd, data):
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            out, _ = proc.communicate(data, timeout=235)
        except BaseException:
            stop_worker(proc)
            raise
        if proc.returncode:
            raise RuntimeError(f"A exited with code {proc.returncode}")
        return receive(io.BytesIO(out))


def archive(users):
    meta = json.loads((REFERENCE / "summary.json").read_text())
    check("reference settings", meta["settings"], SETTINGS)
    rows = [json.loads(line) for line in (REFERENCE / "pairs.jsonl").read_text().splitlines()]
    return [p for p in rows if p["run_delay_ms"] == FAULT_MS and p["baseline"]["user"] <= users]


def summarize(local, measured, settings, mode):
    """Reject missing, reordered or unmatched requests before publishing any totals."""
    users = settings["users"]
    schedule = [(phase, u) for phase in PHASES for u in range(1, users + 1)]
    for pairs in (local, measured):
        check("matched pair count", len(pairs), len(schedule))
        for p, (phase, user) in zip(pairs, schedule):
            check("placement / fault", (p["layout"], p["run_delay_ms"]), ("uniform", FAULT_MS))
            for arm in ARMS:
                r = p[arm]
                delayed = phase == "delayed"
                check("replay schedule", (r["phase"], r["user"], r["seed"], r["target"],
                      r["delay_ms"], r["cutoff_ms"], r["planned_ms"], r["hedge_ms"],
                      r["replica_delay_ms"]),
                      (phase, user, settings["seed"], 2, FAULT_MS if delayed else 0,
                       settings["cutoff_ms"], (user-1) * (550 if delayed else 15),
                       settings["hedge_ms"] if arm == "backup" else None,
                       0 if arm == "backup" else None))
    for a, b in zip(local, measured):
        for arm in ARMS:
            check("reference top ten", b[arm]["full"], a[arm]["full"])
    rows = []
    for phase in ("all", *PHASES):
        for source, pairs in (("archived_local", local), (mode, measured)):
            group = [p for p in pairs if phase == "all" or p["baseline"]["phase"] == phase]
            rows.append(dict(source=source, phase=phase, n_per_policy=len(group),
                             **paired_metrics(group)))
    return rows


def main(argv=None, *, worker_command=command):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--rehearse", action="store_true", help="loopback only, never use SSH")
    group.add_argument("--primary", help="SSH destination for client, coordinator and primaries")
    parser.add_argument("--replica", help="SSH destination for the healthy replica")
    parser.add_argument("--replica-ip", type=private_ip, help="B's private IPv4 reachable from A")
    parser.add_argument("--port", type=int, default=0, help="B's HTTP port (0 chooses a free port)")
    parser.add_argument("--arch", choices=("amd64", "arm64"), default="amd64", help="remote Linux CPU")
    parser.add_argument("--users", type=int, default=100, help="reduce only for a local smoke test")
    parser.add_argument("--output", type=Path, required=True, help="new directory on this computer")
    args = parser.parse_args(argv)
    if args.rehearse:
        if args.replica is not None or args.replica_ip or args.port:
            parser.error("rehearsal uses only ephemeral loopback listeners")
    else:
        if not args.primary or not args.replica or args.primary == args.replica:
            parser.error("specify distinct --primary and --replica SSH destinations")
        if args.users != SETTINGS["users"]:
            parser.error("remote validation requires all 100 users")
    if not 1 <= args.users <= 100 or not (args.port == 0 or 1024 <= args.port <= 65535):
        parser.error("expected 1–100 users and port 0 or 1024–65535")
    if args.output.exists():
        parser.error("choose a new output directory")

    local = archive(args.users)
    mode = "rehearsal" if args.rehearse else "two_host"
    settings = dict(SETTINGS, users=args.users)
    summarize(local, local, settings, mode)  # Validate the reference before starting any workers.
    common = dict(run=secrets.token_hex(12), rehearse=args.rehearse, arch=args.arch)
    go = os.environ.get("GO", "go")
    env = dict(os.environ, CGO_ENABLED="0")
    if not args.rehearse:
        env.update(GOOS="linux", GOARCH=args.arch)
    with TemporaryDirectory() as tmp:
        subprocess.run([go, "build", "-trimpath", "-buildvcs=false", "-o", tmp,
                        "./cmd/shard", "./cmd/coordinator"], cwd=ROOT, check=True, env=env)
        a, b = [package(Path(tmp), role) for role in ("A", "B")]

    print(f"{mode}: {args.users} users per phase, {FAULT_MS} ms primary delay", flush=True)
    started = datetime.now(timezone.utc).isoformat()
    replica_data = payload(b, role="B", ip=args.replica_ip, port=args.port, **common)
    with replica_process(worker_command(args.replica), replica_data) as endpoint:
        data = payload(a, role="A", users=args.users, **endpoint, **common)
        result = run_primary(worker_command(args.primary), data)
    check("worker settings", result["settings"], settings)
    pairs = result.pop("pairs")
    rows = summarize(local, pairs, settings, mode)
    result.update(mode=mode, started_utc=started, run_id=common["run"],
                  different_boot_ids_checked=not args.rehearse, primary_delay_ms=FAULT_MS,
                  replica_probe_excluded=1, reference=str(REFERENCE.relative_to(ROOT)),
                  reference_sha256=hashlib.sha256((REFERENCE / "pairs.jsonl").read_bytes()).hexdigest(),
                  full_replay=rows[:2])
    args.output.mkdir(parents=True, exist_ok=False)
    with (args.output / "pairs.jsonl").open("x") as f:
        for pair in pairs:
            print(json.dumps(dict(pair, mode=mode), separators=(",", ":")), file=f)
    write_csv(args.output / "comparison.csv", rows)
    (args.output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    for row in rows[:2]:
        print(f"{row['source']} all: pass {row['baseline_on_time_ge9_pct']:.2f}% -> "
              f"{row['backup_on_time_ge9_pct']:.2f}%, "
              f"{row['backup_extra_rpc_per_100']:.2f} extra RPCs/100")


if __name__ == "__main__":
    main()
