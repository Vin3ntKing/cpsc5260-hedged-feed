"""Compare a real four-process feed with an independent, exhaustive ranking."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import subprocess
from contextlib import ExitStack, contextmanager
from tempfile import TemporaryDirectory
from urllib.request import ProxyHandler, build_opener


ROOT = Path(__file__).resolve().parent
HTTP = build_opener(ProxyHandler({}))


def exhaustive(seed, user):
    # Enumerate the whole catalog directly. No shard selection or local top-k.
    def score(video):
        key = f"{seed}:{user}:{video}".encode("ascii")
        return int(hashlib.sha256(key).hexdigest()[:3], 16)

    videos = [{"id": v, "score": score(v)} for v in range(1, 3001)]
    return sorted(videos, key=lambda v: (-v["score"], v["id"]))


@contextmanager
def service(binary, *args):
    with subprocess.Popen(
        [binary, "-listen=127.0.0.1:0", *args], stdout=subprocess.PIPE, text=True
    ) as proc:
        try:
            if not select.select([proc.stdout], [], [], 10)[0]:
                raise RuntimeError(f"{binary.name} did not start within 10 seconds")
            url = proc.stdout.readline().strip()
            if not url.startswith("http://127.0.0.1:"):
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


def verify(shards, coordinator, seed, users):
    ties = 0
    for user in range(1, users + 1):
        full = exhaustive(seed, user)
        label = f"seed={seed} user={user}"
        if user == 1:
            # Probe each shard independently, outside the feed request path.
            for i, addr in enumerate(shards):
                local = [v for v in full if (v["id"] - 1) % 3 == i]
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
def cluster(seed, *, delay_shard=None, cutoff_ms=None, hedge_ms=None, count_all=False):
    """Yield server URLs (primaries first, then optional replica) and coordinator."""
    with TemporaryDirectory() as tmp, ExitStack() as stack:
        subprocess.run(
            [os.getenv("GO", "go"), "build", "-o", tmp, "./cmd/shard", "./cmd/coordinator"],
            cwd=ROOT, check=True,
        )
        shards = []
        for i in range(3):
            flags = [f"-id={i}", f"-seed={seed}"]
            if i == delay_shard or count_all:
                flags.append("-enable-delay")
            shards.append(stack.enter_context(service(Path(tmp) / "shard", *flags)))
        flags = ["-shards=" + ",".join(shards)]
        if cutoff_ms is not None:
            flags.append(f"-cutoff={cutoff_ms}ms")
        if hedge_ms is not None:
            replica = stack.enter_context(
                service(Path(tmp) / "shard", "-id=2", f"-seed={seed}", "-enable-delay")
            )
            shards.append(replica)
            flags.extend([f"-replica={replica}", f"-hedge-after={hedge_ms}ms"])
        coordinator = stack.enter_context(
            service(Path(tmp) / "coordinator", *flags)
        )
        yield shards, coordinator


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=5260)
    parser.add_argument("--users", type=int, default=100)
    args = parser.parse_args()
    if args.users < 1 or not 0 <= args.seed < 2**64:
        parser.error("users must be positive and seed must fit uint64")

    with cluster(args.seed) as (shards, coordinator):
        verify(shards, coordinator, args.seed, args.users)


if __name__ == "__main__":
    main()
