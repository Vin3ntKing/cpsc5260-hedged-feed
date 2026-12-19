"""Regression checks for the units and grouping of the paper tables."""

import unittest

from summarize_multiseed import aggregate, paired_metrics, policy_metrics


def response(elapsed, overlap=10, sent=False):
    return dict(elapsed_ms=elapsed, overlap=overlap, full=[{"id": 1}],
                returned=[{"id": 1}], missing=[], target_missed=False,
                backup_sent=sent, backup_won=False)


class ReplayStatsTest(unittest.TestCase):
    def test_budget_and_overlap_are_inclusive(self):
        rows = [response(550, 9), response(550.01, 10, True), response(1, 8), response(500)]
        result = policy_metrics(rows)
        self.assertEqual(result["on_time_ge9_pct"], 50)
        self.assertEqual(result["over_budget_pct"], 25)
        self.assertEqual(result["extra_rpc_per_100"], 25)
        self.assertEqual(result["target_missed_pct"], 0)

    def test_whole_run_percentile_uses_all_requests(self):
        samples = [response(1)] * 200 + [response(15)] * 97 + [response(60)] * 3
        self.assertEqual(policy_metrics(samples)["p99_ms"], 15)
        self.assertEqual(policy_metrics(samples[-100:])["p99_ms"], 60)

    def test_differences_are_paired_before_sample_sd(self):
        results = []
        for seed, t in [(5260, 20), (42, 30), (2026, 40)]:
            pair = dict(baseline=response(t), backup=response(t-5, sent=True), recovered_ids=[])
            results.append(dict(seed=seed, layout="uniform", replica="healthy", primary_ms=20,
                                phase="delayed", n_per_policy=100, **paired_metrics([pair]*100)))
        metrics = {row["metric"]: row for row in aggregate(results)}
        self.assertEqual(metrics["baseline_p99_ms"]["sample_sd"], 10)
        self.assertEqual(metrics["p99_saved_ms"]["mean"], 5)
        self.assertEqual(metrics["p99_saved_ms"]["sample_sd"], 0)
        with self.assertRaises(ValueError):
            aggregate(results[:-1])


if __name__ == "__main__":
    unittest.main()
