"""Compact Macintosh (128K, 512K, Plus, SE, Classic) lock, asset, and patch tests."""
import hashlib
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT / 'emulator/manifests/m68k.lock.json').read_text())


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def touched(rel: str) -> list[str]:
    return re.findall(r'^\+\+\+ b/(\S+)', (ROOT / rel).read_text(), re.M)


class Compact68kSources(unittest.TestCase):
    def test_retroboot_assets_match_hashes(self):
        assets = LOCK.get('retroboot_assets', [])
        self.assertEqual(len(assets), 6)
        expected_destinations = {
            'hw/m68k/mac_compact.c',
            'include/hw/m68k/mac_compact.h',
            'hw/block/mac_iwm.c',
            'include/hw/block/mac_iwm.h',
            'hw/scsi/ncr5380.c',
            'include/hw/scsi/ncr5380.h',
        }
        self.assertEqual({a['destination'] for a in assets}, expected_destinations)
        for entry in assets:
            p = ROOT / entry['path']
            self.assertTrue(p.is_file(), entry['path'])
            self.assertEqual(sha(p), entry['sha256'], entry['path'])
            self.assertEqual(p.stat().st_size, entry['bytes'], entry['path'])

    def test_compact68k_build_patch_pinned(self):
        patches = {e['path']: e for e in LOCK['retroboot_patches']}
        rel = 'emulator/compact68k/qemu-compact68k-build.patch'
        self.assertIn(rel, patches)
        entry = patches[rel]
        self.assertFalse(entry['shared_with_ppc'])
        self.assertEqual(sha(ROOT / rel), entry['sha256'])
        self.assertEqual(sorted(entry['files']), sorted(set(touched(rel))))
        self.assertEqual(LOCK['feature_patches'].get('compact-mac-1'),
                         'qemu-compact68k-build.patch')

    def test_q800_and_24bit_property_isolation(self):
        patches = {e['path']: e for e in LOCK['retroboot_patches']}
        entry = patches['emulator/compact68k/qemu-compact68k-build.patch']
        self.assertNotIn('hw/m68k/q800.c', entry['files'])
        self.assertNotIn('include/hw/m68k/q800.h', entry['files'])
        patch = (ROOT / 'emulator/compact68k/qemu-compact68k-build.patch').read_text()
        self.assertIn('DEFINE_PROP_BOOL("addr-24bit", M68kCPU, addr_24bit, false)', patch)

    def test_compact_machines_and_devices_declared(self):
        src = (ROOT / 'emulator/compact68k/hw_m68k_mac_compact.c').read_text()
        for machine in ('mac128k', 'mac512k', 'macplus', 'macse', 'macclassic'):
            self.assertIn(f'MACHINE_TYPE_NAME("{machine}")', src, machine)
        self.assertIn('"rom-disk"', src)
        self.assertIn('object_property_set_bool(OBJECT(&m->cpu), "addr-24bit", true', src)
        self.assertIn('"drive-sel"', src)
        self.assertIn('unmapped_rom', src)
        self.assertIn('"restart-resets"', src)
        self.assertIn('cpu->reset_insns = 1;', src)
        self.assertIn('(v1s->adb_data_out[0] & 0xf) == 0xc', src)
        self.assertIn('v1s->adb_waiting_sr', src)
        self.assertIn('reg == 2 && ch == 0', src)
        self.assertIn('reg == 15', src)

        iwm = (ROOT / 'emulator/compact68k/hw_block_mac_iwm.c').read_text()
        self.assertIn('"mac-iwm"', (ROOT / 'emulator/compact68k/include_hw_block_mac_iwm.h').read_text())
        self.assertIn('DC42_HEADER_SIZE', iwm)
        self.assertIn('mac_iwm_build_mfm_track', iwm)
        self.assertIn('case SONY_CLEAR_INDEX:', iwm)
        self.assertIn('mac_iwm_set_drive_sel', iwm)
        self.assertIn('mac_iwm_pwm_rpm_x10', iwm)
        self.assertIn('pwm_lfsr_step', iwm)

        scsi = (ROOT / 'emulator/compact68k/hw_scsi_ncr5380.c').read_text()
        self.assertIn('"ncr5380"', (ROOT / 'emulator/compact68k/include_hw_scsi_ncr5380.h').read_text())
        self.assertIn('addr & 0x200', scsi)
        self.assertIn('pending_phase_req', scsi)
        self.assertIn('dma_send', scsi)

        cd_patch = (ROOT / 'emulator/patches/retroboot-m68k-scsi-cd.patch').read_text()
        self.assertIn('case 0x31:', cd_patch)
        self.assertIn('case SET_CD_SPEED:', cd_patch)

    def test_verify_and_prepare_scripts_wired(self):
        prep = (ROOT / 'emulator/scripts/prepare_sources.py').read_text()
        self.assertIn("lock.get('retroboot_assets'", prep)
        vp = (ROOT / 'emulator/scripts/verify_package_m68k.py').read_text()
        for machine in ('mac128k', 'mac512k', 'macplus', 'macse', 'macclassic'):
            self.assertIn(machine, vp)
        self.assertIn('mac-iwm', vp)
        self.assertIn('ncr5380', vp)


if __name__ == '__main__':
    unittest.main()
