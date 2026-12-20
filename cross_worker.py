"""Run one side of the CPU validation. Started by run_cross_machine.py."""

import hashlib
import io
import ipaddress
import json
import os
from pathlib import Path
import platform
import signal
import sys
from contextlib import redirect_stdout
from types import SimpleNamespace

from verify import ROOT, check, exhaustive, request, service

SETTINGS = dict(seed=5260, users=100, layout="uniform", hedge_ms=10,
                delay_replica=False, cutoff_ms=500, budget_ms=550, target=2)
FAULT_MS = 750
PREFIX = "feed-validation-v1 "


def send(message):
    # Some cluster login scripts print a banner before the worker starts.
    print("\n" + PREFIX + json.dumps(message), file=sys.__stdout__, flush=True)


def private_ip(value):
    ip = ipaddress.IPv4Address(value)
    if not any(ip in ipaddress.ip_network(block) for block in
               ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        raise ValueError("use B's assigned private IPv4 address via --replica-ip")
    return str(ip)


def boot_tag(run):
    # Compare Linux kernels even when SSH aliases differ or $HOME is shared.
    # Do not copy a persistent host identifier into the results.
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    if not boot:
        raise RuntimeError("cannot confirm host identity")
    return hashlib.sha256((run + boot).encode()).hexdigest()


def check_hosts(primary, replica):
    if not primary or not replica or primary == replica:
        raise RuntimeError("two distinct Linux hosts required, check the SSH destinations")


class Replica:
    def __init__(self, url, run):
        self.url = url
        self.run = run

    def count(self):
        state = request(self.url + "/stats")
        check("replica run", state["run"], self.run)
        return state["requests"]

    def probe(self, seed):
        # This one check precedes all phase counters and is never a timed RPC.
        check("fresh replica", self.count(), 0)
        expected = [v for v in exhaustive(seed, 1) if (v["id"] - 1) % 3 == 2][:10]
        check("shard 2 probe", request(self.url + "/candidates?user=1", data=b""),
              {"shard": 2, "videos": expected})
        check("probe receipt", self.count(), 1)


def serve(cfg, tag):
    host = "127.0.0.1"
    if not cfg["rehearse"]:
        addr = cfg.get("ip")
        if not addr:
            connection = os.environ.get("SSH_CONNECTION", "").split()
            if len(connection) != 4:
                raise ValueError("specify B's private address with --replica-ip")
            addr = connection[2]
        host = private_ip(addr)
    with service(ROOT / "shard", "-id=2", f"-seed={SETTINGS['seed']}",
                 "-stats-id=" + cfg["run"], host=host, port=cfg["port"]) as url:
        send({"url": url, "tag": tag})
        # The controller keeps stdin open while A runs. EOF releases B.
        sys.stdin.buffer.read(1)


def replay(cfg, tag):
    from compare import compare
    from layout import UNIFORM
    from slow_shard import reference

    if not cfg["rehearse"]:
        check_hosts(tag, cfg["tag"])
    args = SimpleNamespace(**SETTINGS)
    args.users = cfg["users"]
    replica = Replica(cfg["url"], cfg["run"])
    replica.probe(args.seed)
    ranks = [reference(args.seed, u, 2) for u in range(1, args.users + 1)]
    raw = io.StringIO()
    phases = compare(args, FAULT_MS, ranks, UNIFORM, raw, binaries=ROOT, replica=replica)
    received = sum(phase["backup"]["server_calls"][3] for phase in phases.values())
    check("replica receipts excluding probe", replica.count() - 1, received)
    if not phases["delayed"]["backup"]["server_calls"][3]:
        raise RuntimeError("no backup requests reached B during the fault")
    send(dict(settings=vars(args), phases=phases,
              pairs=[json.loads(line) for line in raw.getvalue().splitlines()]))


def run(cfg):
    def stop(signum, frame):
        raise RuntimeError(f"worker stopped (signal {signum})")

    for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGALRM):
        signal.signal(sig, stop)
    signal.alarm(245 if cfg["role"] == "B" else 210)
    # The serving path must not use an HTTP proxy configured on a login host.
    os.environ.update(NO_PROXY="*", no_proxy="*", GOMAXPROCS="4")
    tag = None
    if not cfg["rehearse"]:
        check("worker OS", platform.system(), "Linux")
        arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine())
        check("worker architecture", arch, cfg["arch"])
        tag = boot_tag(cfg["run"])
    with redirect_stdout(sys.stderr):
        if cfg["role"] == "B":
            serve(cfg, tag)
        else:
            replay(cfg, tag)
