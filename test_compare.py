"""Checks for the two shard-2 failure placements, without live services."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from compare import metrics, phase_delays
from slow_shard import measure, reference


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
