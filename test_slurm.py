"""Check the course launcher and both sides of the recorded comparison offline."""

import hashlib
import io
import json
from pathlib import Path
import shlex
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import run_cross_machine as replay
import run_slurm


class SlurmTest(unittest.TestCase):
    def test_both_steps_use_one_job_and_distinct_nodes(self):
        for host in ("penny1", "penny2"):
            cmd = run_slurm.step_command(["ssh", "gateway"], "274", host)
            step = shlex.split(cmd[-1])
            self.assertEqual(step[0], "srun")
            self.assertIn("--jobid=274", step)
            self.assertIn("--nodelist=" + host, step)
            self.assertEqual(step[-2:], [host, "274"])
            self.assertTrue(step[-3].endswith(replay.STAGE))
            compile(step[-3], "slurm-step", "exec")
        with self.assertRaises(ValueError):
            run_slurm.step_command([], "274", "other")

    def test_release_on_failure(self):
        with patch("run_slurm.subprocess.Popen") as launch, \
                patch("run_slurm.select.select", return_value=([1], [], [])):
            lease = launch.return_value.__enter__.return_value
            lease.stdout = io.BytesIO(b'ALLOC ["274", "penny[1-2]"]\n')
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                with run_slurm.allocation(["ssh", "gateway"]) as (job, nodes):
                    self.assertEqual((job, nodes), ("274", "penny[1-2]"))
                    raise RuntimeError("interrupted")
            lease.stdin.close.assert_called_once()
            lease.wait.assert_called_once_with(timeout=20)

    def test_rebuild_archived_comparison(self):
        root = replay.ROOT / "results/two-host"
        summary = json.loads((root / "summary.json").read_text())
        job = json.loads((root / "slurm.json").read_text())
        scheduler = dict(line.split("=", 1) for line in (root / "scheduler.txt").read_text().splitlines())
        self.assertEqual(scheduler["JobId"], job["job"])
        self.assertEqual(scheduler["JobState"], "COMPLETED")
        self.assertEqual(scheduler["ExitCode"], "0:0")
        self.assertTrue(summary["different_boot_ids_checked"])
        self.assertEqual(summary["mode"], "two_host")
        self.assertEqual(summary["settings"], replay.SETTINGS)
        self.assertEqual(summary["primary_delay_ms"], replay.FAULT_MS)
        self.assertEqual(replay.ROOT / summary["reference"], replay.REFERENCE)
        raw = (replay.REFERENCE / "pairs.jsonl").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), summary["reference_sha256"])

        local = replay.archive(summary["settings"]["users"])
        pairs = [json.loads(s) for s in (root / "pairs.jsonl").read_text().splitlines()]
        rows = replay.summarize(local, pairs, summary["settings"], "two_host")
        for a, b in zip(local, pairs):
            self.assertEqual(b["mode"], "two_host")
            for arm in replay.ARMS:
                self.assertEqual(a[arm]["returned"], b[arm]["returned"])
        with TemporaryDirectory() as tmp:
            dest = Path(tmp) / "comparison.csv"
            replay.write_csv(dest, rows)
            self.assertEqual(dest.read_text(), (root / "comparison.csv").read_text())


if __name__ == "__main__":
    unittest.main()
