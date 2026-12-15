"""Run one synthetic OS X package check and bound its emulator lifetime."""
import os
import signal
import subprocess


def run_qtest(argv, *, timeout):
    with subprocess.Popen(argv, start_new_session=True, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            # The test process can be blocked on QEMU. Terminating the
            # script alone leaves a running emulator on the builder.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
            raise
        return subprocess.CompletedProcess(argv, proc.returncode, stdout, stderr)
