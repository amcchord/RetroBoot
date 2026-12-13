"""Pin the Mac99 G4 watchdog to its device and interrupt-delivery paths."""
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
PATH = 'emulator/patches/retroboot-cuda-idle-watchdog.patch'


class CudaIdleSources(unittest.TestCase):
    def test_lock_and_scope(self):
        series = json.loads((ROOT / 'emulator/manifests/sources.lock.json').read_bytes())['retroboot_patches']
        paths = [entry['path'] for entry in series]
        self.assertEqual(paths.count(PATH), 1)
        self.assertGreater(paths.index(PATH), paths.index('emulator/patches/retroboot-cuda-idle-interrupt.patch'))
        entry = series[paths.index(PATH)]
        patch = (ROOT / PATH).read_bytes()
        self.assertEqual(entry['sha256'], hashlib.sha256(patch).hexdigest())
        touched = [line.split()[2][2:] for line in patch.decode().splitlines()
                   if line.startswith('diff --git ')]
        self.assertEqual(touched, entry['files'])
        self.assertEqual(touched, ['hw/misc/macio/cuda.c', 'hw/ppc/mac_newworld.c',
                                   'include/hw/misc/macio/cuda.h', 'target/ppc/cpu.h',
                                   'target/ppc/excp_helper.c'])

    def test_external_interrupts_only(self):
        patch = (ROOT / PATH).read_text()
        self.assertIn('excp == POWERPC_EXCP_EXTERNAL && env->track_external_irq', patch)
        self.assertIn('machine->smp.cpus == 1 && env->excp_model == POWERPC_EXCP_74xx', patch)
        self.assertIn('timer_mod(s->idle_irq_timer, last + s->idle_irq_ms)', patch)
        self.assertIn('DEFINE_PROP_BOOL("idle-watchdog", CUDAState, idle_watchdog, true)', patch)
        self.assertIn('idle-watchdog=<bool>.*default: on',
                      (ROOT / 'emulator/scripts/verify_package.py').read_text())
