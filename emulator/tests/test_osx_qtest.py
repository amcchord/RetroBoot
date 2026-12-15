"""Synthetic package checks own the emulator they start."""
from pathlib import Path
import signal
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from osx_qtest import run_qtest


class QtestRunnerTests(unittest.TestCase):
    def test_keeps_exit_status_and_diagnostics(self):
        result = run_qtest([sys.executable, "-c",
                            "import sys; print('out'); print('err', file=sys.stderr); sys.exit(6)"],
                           timeout=10)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (6, "out\n", "err\n"))

    def test_timeout_kills_only_the_test_session_and_drains_output(self):
        for failure in (None, ProcessLookupError()):
            with self.subTest(failure=failure), mock.patch("osx_qtest.subprocess.Popen") as popen, \
                    mock.patch("osx_qtest.os.killpg", side_effect=failure) as killpg:
                proc = popen.return_value.__enter__.return_value
                proc.pid = 123
                proc.communicate.side_effect = [subprocess.TimeoutExpired("check", 3), ("", "")]
                with self.assertRaises(subprocess.TimeoutExpired):
                    run_qtest(["check"], timeout=3)
                self.assertTrue(popen.call_args.kwargs["start_new_session"])
                killpg.assert_called_once_with(proc.pid, signal.SIGKILL)
                self.assertEqual(proc.communicate.call_args_list, [mock.call(timeout=3), mock.call()])
