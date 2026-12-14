"""Static catalog placement for the synthetic replay. Index by video ID minus one."""

import hashlib


UNIFORM = tuple(index % 3 for index in range(3000))
HOT_COUNT = 450


def score(seed, user, video):
    return int(hashlib.sha256(f"{seed}:{user}:{video}".encode("ascii")).hexdigest()[:3], 16)


def placement(layout, seed, users):
    if layout == "uniform":
        return UNIFORM
    if layout != "skewed":
        raise ValueError(f"unknown layout: {layout}")

    # The replay cohort defines a controlled stress case. Build a single map
    # before serving any traffic, without changing any score or shard size.
    ids = range(1, len(UNIFORM) + 1)

    def peak(video):
        return max(score(seed, user, video) for user in range(1, users + 1))

    hot = set(sorted(ids, key=lambda video: (-peak(video), video))[:HOT_COUNT])
    incoming = [v for v in ids if v in hot and UNIFORM[v - 1] != 2]
    outgoing = [v for v in ids if v not in hot and UNIFORM[v - 1] == 2]
    owners = list(UNIFORM)
    # At most 450 videos have to fit in 1,000 slots. Swap in ID order.
    for src, dst in zip(incoming, outgoing):
        owners[src - 1], owners[dst - 1] = 2, owners[src - 1]
    return tuple(owners)
