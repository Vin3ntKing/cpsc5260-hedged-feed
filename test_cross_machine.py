"""Exercise the cross-host guardrails without requiring an account or a network."""

from contextlib import redirect_stderr
from copy import deepcopy
import io
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from compare import replay
from cross_worker import PREFIX, SETTINGS, Replica, check_hosts, private_ip
from run_cross_machine import archive, command, main, package, receive, summarize


class DeploymentTest(unittest.TestCase):
    def test_no_implicit_destination(self):
        for flags in ([], ["--primary", "a"], ["--primary", "a", "--replica", "a"],
                      ["--primary", "a", "--replica", "b", "--users", "1"],
                      ["--rehearse", "--replica", "b"], ["--rehearse", "--replica", ""]):
            with self.subTest(flags=flags), redirect_stderr(io.StringIO()), \
                    patch("sys.argv", ["run_cross_machine.py", "--output", "example", *flags]), \
                    self.assertRaises(SystemExit) as exit_code:
                main()
            self.assertEqual(exit_code.exception.code, 2)
        self.assertNotEqual(command(None)[0], "ssh")
        self.assertEqual(command("example")[0], "ssh")

    def test_ignore_login_banner_but_require_worker_output(self):
        reply = "Welcome!\n" + PREFIX + '{"ok":true}\n'
        self.assertEqual(receive(io.BytesIO(reply.encode())), {"ok": True})
        with self.assertRaises(RuntimeError):
            receive(io.BytesIO(b"Welcome!\n"))

    def test_same_host_even_with_two_aliases(self):
        for pair in [("host", "host"), ("", "other"), ("host", None)]:
            with self.assertRaises(RuntimeError):
                check_hosts(*pair)
        check_hosts("a", "b")

    def test_require_private_network(self):
        for ip in ("0.0.0.0", "127.0.0.1", "169.254.1.1", "8.8.8.8", "::1", "172.32.0.1"):
            with self.assertRaises(ValueError):
                private_ip(ip)
        self.assertEqual(private_ip("172.18.1.3"), "172.18.1.3")

    def test_wrong_replica_is_a_hard_error(self):
        with patch("cross_worker.request", return_value={"run": "stale", "requests": 0}), \
                self.assertRaisesRegex(AssertionError, "replica run"):
            Replica("http://example", "current").probe(5260)

    def test_external_replica_cannot_be_delayed(self):
        args = SimpleNamespace(**dict(SETTINGS, delay_replica=True))
        with self.assertRaisesRegex(ValueError, "stay healthy"):
            replay(args, [], 750, 10, None, replica=Replica("http://example", "test"))

    def test_upload_allowlist(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("shard", "coordinator", "private"):
                (Path(tmp) / name).touch()
            for role in ("A", "B"):
                with zipfile.ZipFile(io.BytesIO(package(Path(tmp), role))) as z:
                    files = {"layout.py", "verify.py", "shard", "cross_worker.py"}
                    if role == "A":
                        files.update({"coordinator", "compare.py", "slow_shard.py"})
                    self.assertEqual(set(z.namelist()), files)


class MatchedReplayTest(unittest.TestCase):
    def test_archived_full_replay_and_phase_denominators(self):
        ref = archive(100)
        rows = summarize(ref, ref, SETTINGS, "rehearsal")
        full, fault = rows[1], rows[5]
        self.assertEqual((full["source"], full["phase"], full["n_per_policy"]),
                         ("rehearsal", "all", 300))
        self.assertEqual(full["baseline_on_time_ge9_pct"], 70)
        self.assertEqual(full["backup_on_time_ge9_pct"], 100)
        self.assertAlmostEqual(full["backup_extra_rpc_per_100"], 100 / 3)
        self.assertEqual(fault["phase"], "delayed")
        self.assertEqual(fault["baseline_on_time_ge9_pct"], 10)
        self.assertEqual(fault["backup_extra_rpc_per_100"], 100)

    def test_mismatched_or_missing_samples_cannot_pass(self):
        ref = archive(2)
        args = dict(SETTINGS, users=2)
        for key, value in (("user", 2), ("planned_ms", 5), ("full", []), ("hedge_ms", 11)):
            changed = deepcopy(ref)
            changed[0]["backup"][key] = value
            with self.subTest(key=key), self.assertRaises(AssertionError):
                summarize(ref, changed, args, "two_host")
        with self.assertRaises(AssertionError):
            summarize(ref, ref[:-1], args, "two_host")


if __name__ == "__main__":
    unittest.main()
