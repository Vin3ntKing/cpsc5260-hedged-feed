"""Check catalog placement and the two shard-2 faults without live services."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from compare import metrics, phase_delays
from layout import HOT_COUNT, UNIFORM, placement
from slow_shard import measure, reference
from verify import exhaustive


class CatalogPlacementTest(unittest.TestCase):
    def test_balanced_and_reproducible(self):
        self.assertEqual(placement("uniform", 5260, 5), tuple(i % 3 for i in range(3000)))
        owners = placement("skewed", 5260, 5)
        self.assertEqual(owners, placement("skewed", 5260, 5))
        self.assertEqual(len(owners), 3000)
        self.assertEqual([owners.count(i) for i in range(3)], [1000] * 3)
        peak = {}
        for user in range(1, 6):
            for video in exhaustive(5260, user):
                key = video["id"]
                peak[key] = max(peak.get(key, 0), video["score"])
        hot = set(sorted(peak, key=lambda v: (-peak[v], v))[:HOT_COUNT])
        self.assertTrue(all(owners[v - 1] == 2 for v in hot))
        source = [UNIFORM[v - 1] for v in sorted(hot) if UNIFORM[v - 1] != 2]
        reserves = [v for v in range(3, 3001, 3) if v not in hot]
        self.assertEqual([owners[v - 1] for v in reserves[:len(source)]], source)
        self.assertEqual(sum(a != b for a, b in zip(owners, UNIFORM)), 2 * len(source))

    def test_only_partial_ranking_depends_on_layout(self):
        owners = placement("skewed", 5260, 100)
        slots = [0, 0, 0]
        for user in range(1, 101):
            expected = exhaustive(5260, user)
            full, partial = reference(5260, user, 2, owners)
            self.assertEqual(full, expected[:10])
            self.assertEqual(partial, [v for v in expected if owners[v["id"] - 1] != 2][:10])
            for v in full:
                slots[owners[v["id"] - 1]] += 1
        self.assertEqual(slots, [154, 170, 676])


class DelayPlacementTest(unittest.TestCase):
    def test_delay_only_on_selected_copies(self):
        for ms in (20, 750):
            self.assertEqual(phase_delays(2, ms, None, True), [0, 0, ms])
            self.assertEqual(phase_delays(2, ms, 10, False), [0, 0, ms, 0])
            self.assertEqual(phase_delays(2, ms, 10, True), [0, 0, ms, ms])
        self.assertEqual(phase_delays(2, 0, 10, True), [0, 0, 0, 0])

    def sample(self, primary_ms, replica_ms, elapsed_ms, *, missing=False, won=False):
        args = SimpleNamespace(seed=5260, cutoff_ms=500, target=2)
        full, partial = reference(args.seed, 10, args.target)
        response = {
            "shards": [0, 1] if missing else [0, 1, 2],
            "videos": partial if missing else full,
            "backup_sent": True, "backup_won": won,
        }
        with patch("slow_shard.request", return_value=response), \
             patch("slow_shard.monotonic_ns", side_effect=[0, elapsed_ms * 1_000_000]):
            return measure("http://localhost", args, "delayed", primary_ms, 10,
                           (full, partial), hedge_ms=10, replica_delay_ms=replica_ms,
                           timing=(0, 0))

    def test_no_replica_win_can_mean_primary_or_neither(self):
        primary = self.sample(20, 20, 24)
        neither = self.sample(750, 750, 503, missing=True)
        self.assertFalse(primary["target_missed"])
        self.assertTrue(neither["target_missed"])
        self.assertEqual(neither["replica_delay_ms"], 750)
        counts = metrics([primary, neither], [2, 2, 2, 2], 550)
        self.assertEqual(counts["backup_sent"], 2)
        self.assertEqual(counts["backup_won"], 0)
        self.assertEqual(counts["target_missed"], 1)
        self.assertEqual(counts["extra_rpc_per_100"], 100)
        self.assertEqual(counts["on_time_ge9"], 1)

    def test_replica_must_finish_before_original_cutoff(self):
        self.assertTrue(self.sample(750, 0, 14, won=True)["backup_won"])
        for replica_ms in (490, 750):
            with self.assertRaisesRegex(AssertionError, "replica could not"):
                self.sample(750, replica_ms, 505, won=True)


if __name__ == "__main__":
    unittest.main()
