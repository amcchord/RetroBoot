"""Pippin runtime, AppleJack gamepad, cursor protocol, and texture-swap lock tests."""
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


class PippinSources(unittest.TestCase):
    def test_retroboot_assets_match_hashes(self):
        assets = LOCK.get('retroboot_assets', [])
        self.assertEqual(len(assets), 15)
        for entry in assets:
            p = ROOT / entry['path']
            self.assertTrue(p.is_file(), entry['path'])
            self.assertEqual(sha(p), entry['sha256'], entry['path'])
            self.assertEqual(p.stat().st_size, entry['bytes'], entry['path'])

    def test_pippin_and_texture_swap_patches_pinned(self):
        patches = {e['path']: e for e in LOCK['retroboot_patches']}
        expected = [
            'emulator/patches/classicmac-texture-swap.patch',
            'emulator/pippin/qemu-pippin-build.patch',
            'emulator/pippin/qemu-pippin-cuda.patch',
            'emulator/pippin/qemu-pippin-ppc603-rfi.patch',
            'emulator/pippin/qemu-pippin-scsi-cd.patch',
            'emulator/pippin/qemu-pippin-cuda-adb-reply.patch',
        ]
        for rel in expected:
            self.assertIn(rel, patches)
            entry = patches[rel]
            self.assertEqual(sha(ROOT / rel), entry['sha256'], rel)
            self.assertEqual(sorted(entry['files']), sorted(set(touched(rel))), rel)

    def test_display_patch_exports_cursor_gamepad_and_bswap32(self):
        text = (ROOT / 'emulator/patches/retroboot-display.patch').read_text()
        for sym in (
            'RBD_MSG_CURSOR',
            'RBD_MSG_MOUSE',
            'RBD_MSG_GAMEPAD',
            'RBDCursor',
            'RBDMouse',
            '/machine/applejack',
            'rbd_cursor_define',
            'rbd_mouse_set',
            'rbd_is_bswap32_format',
            'rbd_copy_full_bswap32',
        ):
            self.assertIn(sym, text, sym)
        rel = (ROOT / 'emulator/patches/retroboot-relative-pointer.patch').read_text()
        self.assertIn('RBD_MSG_POINTER_REL', rel)

    def test_manifest_and_verify_advertise_pippin_and_cursor(self):
        pm = (ROOT / 'emulator/scripts/package_manifest.py').read_text()
        self.assertIn('pippin-runtime-1', pm)
        self.assertIn('display-cursor-1', pm)
        vp = (ROOT / 'emulator/scripts/verify_package.py').read_text()
        self.assertIn("'-M', 'pippin,help'", vp)
        self.assertIn("'adb-applejack,help'", vp)
        self.assertIn('pippin-runtime-1', vp)
        self.assertIn('display-cursor-1', vp)

    def test_applejack_handler_switch_reaches_the_button_protocol(self):
        """Issue #14: the Pippin ROM only selects handler 0x46 when Talk replies carry the
        command byte and the AppleJack refuses handlers 2 and 4."""
        patch = (ROOT / 'emulator/pippin/qemu-pippin-cuda-adb-reply.patch').read_text()
        self.assertIn('DEFINE_PROP_BOOL("adb-reply-cmd", CUDAState, adb_reply_cmd, false)', patch)
        self.assertIn('obuf[2] = data[1];', patch)
        gc = (ROOT / 'emulator/pippin/hw_misc_macio_grandcentral.c').read_text()
        self.assertIn('qdev_prop_set_bit(DEVICE(&s->cuda), "adb-reply-cmd", true);', gc)
        aj = (ROOT / 'emulator/pippin/hw_input_adb-applejack.c').read_text()
        accept = re.search(r'if \((buf\[2\] == [^)]*)\) \{\s*d->handler = buf\[2\];', aj)
        self.assertIsNotNone(accept)
        self.assertEqual(sorted(re.findall(r'buf\[2\] == (\w+)', accept.group(1))),
                         ['APPLEJACK_DEFAULT_HANDLER_ID', 'APPLEJACK_HANDLER_ID'])
        self.assertIn('#define APPLEJACK_HANDLER_ID         0x46', aj)
        # A handler change leaves the address alone (only the 0x00/0xFD/0xFE commands move it).
        listen = aj[aj.index('case ADB_WRITEREG:'):aj.index('case ADB_READREG:')]
        self.assertEqual(listen.count('d->devaddr = buf[1] & 0x0F;'), 1)


if __name__ == '__main__':
    unittest.main()
