"""Compare a real four-process feed with an independent, exhaustive ranking."""

import argparse
import json
import os
from pathlib import Path
import select
import subprocess
from contextlib import ExitStack, contextmanager
from tempfile import TemporaryDirectory
from urllib.request import ProxyHandler, build_opener

from layout import UNIFORM, placement, score


ROOT = Path(__file__).resolve().parent
HTTP = build_opener(ProxyHandler({}))


def exhaustive(seed, user):
    # Enumerate the whole catalog directly. No shard selection or local top-k.
    videos = [{"id": v, "score": score(seed, user, v)} for v in range(1, 3001)]
    return sorted(videos, key=lambda v: (-v["score"], v["id"]))


@contextmanager
def service(binary, *args, host="127.0.0.1", port=0):
    with subprocess.Popen(
        [binary, f"-listen={host}:{port}", *args], stdout=subprocess.PIPE, text=True
    ) as proc:
        try:
            if not select.select([proc.stdout], [], [], 10)[0]:
                raise RuntimeError(f"{binary.name} did not start within 10 seconds")
            url = proc.stdout.readline().strip()
            if not url.startswith(f"http://{host}:"):
                raise RuntimeError(f"{binary.name} failed to report its address")
            print(f"{binary.name} pid={proc.pid} {url}", flush=True)
            yield url
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def request(url, data=None, timeout=5):
    with HTTP.open(url, data=data, timeout=timeout) as response:
        return json.load(response)


def check(label, got, want):
    if got != want:
        raise AssertionError(f"{label}\nexpected {want}\nreceived {got}")


def verify(shards, coordinator, seed, users, owners=UNIFORM):
    ties = 0
    for user in range(1, users + 1):
        full = exhaustive(seed, user)
        label = f"seed={seed} user={user}"
        if user == 1 or owners != UNIFORM:
            # Probe each shard independently, outside the feed request path.
            for i, addr in enumerate(shards):
                local = [v for v in full if owners[v["id"] - 1] == i]
                got = request(f"{addr}/candidates?user={user}", data=b"")
                check(f"{label} shard={i}", got, {"shard": i, "videos": local[:10]})

        result = request(f"{coordinator}/feed?user={user}")
        check(label, result, {"shards": [0, 1, 2], "videos": full[:10]})
        ties += full[9]["score"] == full[10]["score"]
        if user == 1:
            print(f"{label} top-10 (id:score)", " ".join(
                f"{v['id']}:{v['score']}" for v in result["videos"]
            ))
    print(f"PASS seed={seed} exact={users}/{users} ties_at_10_11={ties}")


@contextmanager
def cluster(seed, *, delay_shard=None, cutoff_ms=None, hedge_ms=None, count_all=False,
            owners=UNIFORM, binaries=None, replica_url=None):
    """Yield server URLs (primaries first, then optional replica) and coordinator."""
    with TemporaryDirectory() as tmp, ExitStack() as stack:
        if binaries is None:
            subprocess.run(
                [os.getenv("GO", "go"), "build", "-o", tmp, "./cmd/shard", "./cmd/coordinator"],
                cwd=ROOT, check=True,
            )
            binaries = Path(tmp)
        common = [f"-seed={seed}"]
        if owners != UNIFORM:
            path = Path(tmp) / "owners.json"
            path.write_text(json.dumps(owners), encoding="utf-8")
            common.append(f"-owners={path}")
        shards = []
        for i in range(3):
            flags = [f"-id={i}", *common]
            if i == delay_shard or count_all:
                flags.append("-enable-delay")
            shards.append(stack.enter_context(service(binaries / "shard", *flags)))
        flags = ["-shards=" + ",".join(shards)]
        if cutoff_ms is not None:
            flags.append(f"-cutoff={cutoff_ms}ms")
        if hedge_ms is not None:
            if replica_url is None:
                replica_url = stack.enter_context(
                    service(binaries / "shard", "-id=2", *common, "-enable-delay")
                )
            shards.append(replica_url)
            flags.extend([f"-replica={replica_url}", f"-hedge-after={hedge_ms}ms"])
        coordinator = stack.enter_context(
            service(binaries / "coordinator", *flags)
        )
        yield shards, coordinator


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=5260)
    parser.add_argument("--users", type=int, default=100)
    parser.add_argument("--layout", choices=("uniform", "skewed"), default="uniform")
    args = parser.parse_args()
    if args.users < 1 or not 0 <= args.seed < 2**64:
        parser.error("users must be positive and seed must fit uint64")

    owners = placement(args.layout, args.seed, args.users)
    with cluster(args.seed, owners=owners) as (shards, coordinator):
        verify(shards, coordinator, args.seed, args.users, owners)


if __name__ == "__main__":
    main()
