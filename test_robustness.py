"""Check threshold rescoring and frozen placement against the archived replays."""

import json
from pathlib import Path
import unittest

from analyze_robustness import analyze, contrasts, passes, sensitivity

RAW = Path(__file__).resolve().parent / "results/multiseed/raw"


class ThresholdTest(unittest.TestCase):
    def test_threshold_and_budget_are_inclusive(self):
        for t in (8, 9, 10):
            self.assertTrue(passes(dict(overlap=t, elapsed_ms=550), t))
            self.assertFalse(passes(dict(overlap=t - 1, elapsed_ms=550), t))
            self.assertFalse(passes(dict(overlap=10, elapsed_ms=550.001), t))

    def test_paired_switches_and_call_cost(self):
        cases = [(7, 10, 15, [1, 2, 3]), (8, 9, 15, [4]), (9, 10, 551, [1]), (10, 10, 3, [])]
        pairs = [dict(baseline=dict(overlap=a, elapsed_ms=500, full=[{"id": 1}]),
                      backup=dict(overlap=b, elapsed_ms=ms, backup_sent=bool(ids)),
                      recovered_ids=ids) for a, b, ms, ids in cases]
        result = sensitivity(pairs, 9)
        self.assertEqual((result["new_pass"], result["lost_pass"]), (2, 1))
        self.assertEqual((result["gain_pp"], result["extra_rpc"]), (25, 3))
        self.assertEqual((result["restored_ids"], result["restored_first"]), (5, 2))

    def test_sample_sd_uses_paired_seed_differences(self):
        rows = []
        for seed, x, delta in [(5260, 20, 1), (42, 55, 0), (2026, 80, -1)]:
            rows.extend([dict(seed=seed, layout="uniform", gain_pp=x),
                         dict(seed=seed, layout="skewed", gain_pp=x + delta)])
        gap, = contrasts(rows[::-1], (), ("gain_pp",))
        self.assertEqual((gap["mean"], gap["sample_sd"], gap["seed_5260"]), (0, 1, 1))
        with self.assertRaises(ValueError):
            contrasts(rows[:-1], (), ("gain_pp",))


class RecordedDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = analyze(RAW)

    def test_phase_counts_and_controls(self):
        rows = self.data["thresholds"]
        self.assertEqual(len(rows), 2 * 2 * 2 * 4 * 3)
        baseline = {"uniform": {8: 95, 9: 36, 10: 11}, "skewed": {8: 4, 9: 0, 10: 0}}
        recovered = {"uniform": (983, 100), "skewed": (1954, 299)}
        for r in rows:
            with self.subTest(row=r):
                delayed = r["phase"] in ("delayed", "all")
                n = 900 if r["phase"] == "all" else 300
                expected = n
                if delayed and r["primary_ms"] == 750:
                    expected -= 300 - baseline[r["layout"]][r["threshold"]]
                backup = n if r["replica"] == "healthy" else expected
                self.assertEqual((r["n"], r["baseline_pass"], r["backup_pass"]),
                                 (n, expected, backup))
                self.assertEqual((r["new_pass"], r["lost_pass"]), (backup - expected, 0))
                self.assertEqual(r["extra_rpc"], 300 if delayed else 0)
                restores = delayed and r["primary_ms"] == 750 and r["replica"] == "healthy"
                self.assertEqual((r["restored_ids"], r["restored_first"]),
                                 recovered[r["layout"]] if restores else (0, 0))

    def test_heldout_users_keep_archived_owners_and_identical_reference(self):
        for seed in (5260, 42, 2026):
            path = RAW / str(seed) / "skewed/one-backup/owners.json"
            owners = json.loads(path.read_text())
            rows = [r for r in self.data["users"] if r["seed"] == seed
                    and r["cohort"] == "heldout"]
            self.assertEqual(len(rows), 200)
            index = {(r["user"], r["layout"]): r for r in rows}
            for user in range(101, 201):
                r = index[user, "skewed"]
                self.assertEqual(r["top10_ids"], index[user, "uniform"]["top10_ids"])
                shards = [owners[int(v) - 1] for v in r["top10_ids"].split()]
                self.assertEqual(r["positions_on_2"], shards.count(2))
                self.assertEqual(r["overlap_without_2"], 10 - shards.count(2))
                self.assertEqual(r["first_on_2"], int(shards[0] == 2))

    def test_offline_totals_count_each_user_once_per_seed_and_layout(self):
        fields = ("n", "positions", "first_choices", "retain_8", "retain_9", "retain_10")
        totals = {(r["cohort"], r["layout"]): tuple(r[k] for k in fields)
                  for r in self.data["cohorts"]}
        self.assertEqual(totals, {
            ("original", "uniform"): (300, 983, 100, 95, 36, 11),
            ("original", "skewed"): (300, 1954, 299, 4, 0, 0),
            ("heldout", "uniform"): (300, 1008, 97, 94, 29, 10),
            ("heldout", "skewed"): (300, 966, 81, 91, 34, 7),
        })


if __name__ == "__main__":
    unittest.main()
