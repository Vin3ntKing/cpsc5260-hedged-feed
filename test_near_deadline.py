"""Offline tests for the near-deadline experiment and the two archived rounds."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import analyze_near_deadline as audit
import run_near_deadline as replay


ARCHIVE = Path(__file__).resolve().parent / "results" / "near-deadline"


class NearDeadlineTests(unittest.TestCase):
    def test_sweep_and_repeat(self):
        for folder, order in [(ARCHIVE, replay.DELAYS), (ARCHIVE / "repeat-01", [497, 498])]:
            with self.subTest(folder=folder):
                raw = folder / "raw"
                records = [json.loads(p.read_text()) for p in raw.glob("*/summary.json")]
                records.sort(key=lambda record: record["started_utc"])
                self.assertEqual([r["delay_ms"] for r in records], order)
                rows = audit.analyze(raw)
                self.assertEqual(len(rows), 3 * len(order))
                self.assertEqual(
                    audit.comparison_csv(rows), (folder / "comparison.csv").read_bytes()
                )

    def test_client_budget_is_distinct_from_collection_cutoff(self):
        # Test the inclusive user budget and the 9/10 overlap rule independently.
        row = dict(
            elapsed_ms=501,
            overlap=10,
            target_missed=False,
            backup_sent=False,
            backup_won=False,
            full=[1],
            returned=[1],
        )
        rows = [row] * 97 + [
            dict(row, elapsed_ms=550, overlap=9, target_missed=True),
            dict(row, elapsed_ms=550.001),
            dict(row, elapsed_ms=503, overlap=8, target_missed=True),
        ]
        summary = audit.metrics(rows)
        self.assertEqual(summary["target_missed"], 2)
        self.assertEqual(summary["on_time_ge9"], 98)
        self.assertEqual(summary["over_budget"], 1)
        self.assertEqual(summary["p99_ms"], 550)

    def test_reject_overwrite_and_invalid_delays_before_starting_services(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            with self.assertRaises(FileExistsError):
                replay.run(path, [497], None)
            for delays in ([0], [-1], [2**32], [498, 498]):
                with self.assertRaises(ValueError):
                    replay.run(path / "raw", delays, None)
            self.assertFalse((path / "raw").exists())


if __name__ == "__main__":
    unittest.main()
