"""Run the matched replay on penny1 and penny2 through one Slurm gateway."""

import argparse
from contextlib import contextmanager
from functools import partial
import json
from pathlib import Path
import select
import shlex
import subprocess
from time import monotonic

import run_cross_machine as replay

PRIMARY, REPLICA = "penny1", "penny2"
# Hold the allocation across the two steps. Closing stdin releases it.
HOLD = """import json, os, sys
print('ALLOC ' + json.dumps([os.environ['SLURM_JOB_ID'], os.environ['SLURM_JOB_NODELIST']]), flush=True)
sys.stdin.buffer.read(1)
"""
CHECK_STEP = """import os, socket, sys
node = socket.gethostname().split('.')[0]
if node != sys.argv[1] or os.environ.get('SLURM_JOB_ID') != sys.argv[2]:
    raise RuntimeError('unexpected allocation or worker node')
print('validated worker', node, 'job', os.environ['SLURM_JOB_ID'],
      'step', os.environ.get('SLURM_STEP_ID'), file=sys.stderr, flush=True)
"""


def step_command(ssh, job, node):
    if node not in (PRIMARY, REPLICA) or not job.isdigit():
        raise ValueError("unexpected node or Slurm job")
    step = ["srun", "--jobid=" + job, "--exact", "--nodes=1", "--ntasks=1",
            "--cpus-per-task=4", "--nodelist=" + node, "python3", "-IBu", "-c",
            CHECK_STEP + replay.STAGE, node, job]
    return ssh + [shlex.join(step)]


@contextmanager
def allocation(ssh):
    cmd = ["salloc", "--immediate=30", "-p", "run", "--nodes=2", "--ntasks-per-node=1",
           "--cpus-per-task=4", "--mem=40G", "--time=00:05:00", "--job-name=feed-check",
           f"--nodelist={PRIMARY},{REPLICA}", "python3", "-IBu", "-c", HOLD]
    with subprocess.Popen(ssh + [shlex.join(cmd)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as lease:
        try:
            if not select.select([lease.stdout], [], [], 50)[0]:
                raise TimeoutError("no Slurm allocation")
            line = lease.stdout.readline()
            if not line.startswith(b"ALLOC "):
                raise RuntimeError("Slurm allocation failed")
            job, nodes = json.loads(line[6:])
            if not job.isdigit():
                raise ValueError("invalid job ID")
            yield job, nodes
        finally:
            lease.stdin.close()
            try:
                lease.wait(timeout=20)
            except subprocess.TimeoutExpired:
                replay.stop_worker(lease)
                raise
        if lease.returncode:
            raise RuntimeError("check Slurm job status before proceeding")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gateway", required=True, help="SSH destination for the login node")
    parser.add_argument("--known-hosts", type=Path)
    parser.add_argument("--identity", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("choose a fresh path")

    ssh = ["ssh", "-aT", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
           "-oClearAllForwardings=yes", "-oUpdateHostKeys=no", "-oConnectTimeout=10",
           "-oServerAliveInterval=10", "-oServerAliveCountMax=2"]
    if args.known_hosts:
        ssh += ["-o", "UserKnownHostsFile=" + str(args.known_hosts.resolve())]
    if args.identity:
        ssh += ["-oIdentitiesOnly=yes", "-i", str(args.identity.resolve())]
    ssh += ["--", args.gateway]

    # Resolve B on the gateway because these names are internal to the cluster.
    addr = subprocess.check_output(ssh + [f"getent ahostsv4 {REPLICA}"], text=True, timeout=20)
    ip = replay.private_ip(next(s.split()[0] for s in addr.splitlines() if "STREAM" in s))
    with allocation(ssh) as (job, nodes):
        started = monotonic()
        print("Acquired", job, nodes, flush=True)
        replay.main(["--primary", PRIMARY, "--replica", REPLICA, "--replica-ip", ip,
                     "--output", str(args.output)], worker_command=partial(step_command, ssh, job))

    elapsed = round(monotonic() - started, 2)
    info = dict(job=job, nodes=nodes, primary=PRIMARY, replica=REPLICA, transport="direct HTTP",
                partition="run", requested_cpus_per_node=4, requested_memory_per_node="40G",
                gpu_requested=False, wall_limit_s=300, allocation_wall_s=elapsed)
    (args.output / "slurm.json").write_text(json.dumps(info, indent=2) + "\n")
    print("Released", job, elapsed, "seconds", flush=True)


if __name__ == "__main__":
    main()
