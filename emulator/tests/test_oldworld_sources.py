"""Old World PowerPC (-M pmac7500) source lock, opt-in isolation, and manifest tests."""
import hashlib
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT / 'emulator/manifests/sources.lock.json').read_text())


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def touched(rel: str) -> list[str]:
    return re.findall(r'^\+\+\+ b/(\S+)', (ROOT / rel).read_text(), re.M)


class OldWorldSources(unittest.TestCase):
    def test_oldworld_assets_match_hashes(self):
        assets = {e['path']: e for e in LOCK.get('retroboot_assets', [])}
        expected = {
            'emulator/oldworld/hw_pci-host_bandit.c': 'hw/pci-host/bandit.c',
            'emulator/oldworld/include_hw_pci-host_bandit.h': 'include/hw/pci-host/bandit.h',
            'emulator/oldworld/hw_display_mac_control.c': 'hw/display/mac_control.c',
            'emulator/oldworld/include_hw_display_mac_control.h': 'include/hw/display/mac_control.h',
            'emulator/oldworld/hw_ppc_mac_pmac7500.c': 'hw/ppc/mac_pmac7500.c',
            'emulator/oldworld/include_hw_ppc_mac_pmac7500.h': 'include/hw/ppc/mac_pmac7500.h',
        }
        for rel, dest in expected.items():
            self.assertIn(rel, assets)
            entry = assets[rel]
            p = ROOT / rel
            self.assertTrue(p.is_file(), rel)
            self.assertEqual(entry['destination'], dest, rel)
            self.assertEqual(sha(p), entry['sha256'], rel)
            self.assertEqual(p.stat().st_size, entry['bytes'], rel)
            self.assertFalse(entry['binary_private_input'], rel)

    def test_oldworld_patches_pinned(self):
        patches = {e['path']: e for e in LOCK['retroboot_patches']}
        expected = [
            'emulator/oldworld/qemu-oldworld-build.patch',
            'emulator/oldworld/qemu-oldworld-604-spr.patch',
            'emulator/oldworld/qemu-oldworld-grandcentral.patch',
            'emulator/oldworld/qemu-oldworld-via-clock.patch',
            'emulator/oldworld/qemu-oldworld-idle.patch',
        ]
        for rel in expected:
            self.assertIn(rel, patches)
            entry = patches[rel]
            self.assertEqual(sha(ROOT / rel), entry['sha256'], rel)
            self.assertEqual(sorted(entry['files']), sorted(set(touched(rel))), rel)

    def test_grandcentral_and_via_additions_are_opt_in_for_pippin_isolation(self):
        gc_patch = (ROOT / 'emulator/oldworld/qemu-oldworld-grandcentral.patch').read_text()
        for prop in (
            'DEFINE_PROP_BOOL("nvram-le", GrandCentralState, nvram_le, false)',
            'DEFINE_PROP_UINT32("board-id", GrandCentralState, board_id, 0)',
            'DEFINE_PROP_BOOL("curio-stub", GrandCentralState, curio_stub, false)',
            'DEFINE_PROP_BOOL("swim3-stub", GrandCentralState, swim3_stub, false)',
            'DEFINE_PROP_BOOL("treq-on-tip-abort", GrandCentralState, treq_on_tip_abort, false)',
            'DEFINE_PROP_UINT32("t2-boot-cap-us", GrandCentralState, t2_boot_cap_us, 0)',
            'DEFINE_PROP_BOOL("treq-on-tip-abort", CUDAState, treq_on_tip_abort, false)',
            'DEFINE_PROP_UINT32("t2-boot-cap-us", MOS6522State, t2_boot_cap_us, 0)',
        ):
            self.assertIn(prop, gc_patch)
        pmac = (ROOT / 'emulator/oldworld/hw_ppc_mac_pmac7500.c').read_text()
        for opt in ('nvram-le', 'board-id', 'curio-stub', 'swim3-stub', 'treq-on-tip-abort', 't2-boot-cap-us'):
            self.assertIn(opt, pmac)

    def test_manifest_and_verify_advertise_pmac7500(self):
        pm = (ROOT / 'emulator/scripts/package_manifest.py').read_text()
        self.assertIn('oldworld-pmac7500-1', pm)
        self.assertIn('qemu-oldworld-build.patch', pm)
        vp = (ROOT / 'emulator/scripts/verify_package.py').read_text()
        self.assertIn('pmac7500', vp)
        self.assertIn('mac-control', vp)
        self.assertIn('monitor-sense', vp)
        self.assertIn('bandit-pcihost', vp)
        self.assertIn('hammerhead', vp)
        self.assertIn('oldworld-pmac7500-1', vp)
        mc = (ROOT / 'emulator/oldworld/hw_display_mac_control.c').read_text()
        self.assertIn('DEFINE_PROP_UINT16("monitor-sense", MacControlState, default_sense, 0x717U)', mc)
        self.assertIn('crsr_pal32', mc)


if __name__ == '__main__':
    unittest.main()
