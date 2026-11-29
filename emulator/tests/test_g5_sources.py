"""Power Mac G5 (cat7/qemu 11.1.50) source lock, EGL seam, and display patch tests."""
import hashlib
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT / 'emulator/manifests/g5.lock.json').read_text())


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def touched(rel: str) -> list[str]:
    return re.findall(r'^\+\+\+ b/(\S+)', (ROOT / rel).read_text(), re.M)


class G5Sources(unittest.TestCase):
    def test_pins_and_firmware_hashes(self):
        self.assertEqual(LOCK['qemu']['commit'], '8aae3e171ea1873104bd81bc438fe0c623c15780')
        self.assertEqual(LOCK['openbios']['commit'], 'de698b8e0edc03800dfe454dc369cc4d67a97866')
        self.assertEqual(
            LOCK['firmware']['openbios-ppc64-g5']['sha256'],
            '109c8418fc4499c60b1500d1e5e7081cc61cfca05f7303e2347cdb6e105d0e6b',
        )
        self.assertEqual(
            LOCK['firmware']['qemu_vga.ndrv']['sha256'],
            '7a8a6599d8d1622a5a3e9a35472bcd5e16a1f38839251f081dd5aeeb3a468ee2',
        )
        self.assertEqual(
            LOCK['firmware']['vgabios-stdvga.bin']['sha256'],
            'e8fc9e55790dbe3cb31f019a3deb57206ba6c54f5e581adb2ab2677a9d391472',
        )

    def test_patch_hashes_and_files(self):
        for entry in LOCK['patches']:
            p = ROOT / entry['path']
            self.assertTrue(p.is_file(), entry['path'])
            self.assertEqual(sha(p), entry['sha256'], entry['path'])
            self.assertEqual(sorted(entry['files']), sorted(set(touched(entry['path']))), entry['path'])

    def test_display_g5_patch_uses_qemu11_1_apis_and_shared_protocol(self):
        text = (ROOT / 'emulator/g5/retroboot-display-g5.patch').read_text()
        for sym in (
            'RBD_MSG_CURSOR',
            'RBD_MSG_MOUSE',
            'RBD_MSG_POINTER_REL',
            'RBD_MSG_GAMEPAD',
            'RBDCursor',
            'RBDMouse',
            'qemu_console_hw_update',
            'qemu_console_register_listener',
            'qemu_console_set_ui_info',
            'qemu_input_key_value_to_linux',
        ):
            self.assertIn(sym, text, sym)

    def test_egl_patch_implements_linux_platform_device_seam(self):
        text = (ROOT / 'emulator/g5/retroboot-g5-ati-r350-egl.patch').read_text()
        for sym in (
            'libEGL.so.1',
            'libGL.so.1',
            'EGL_PLATFORM_DEVICE_EXT',
            'RETROBOOT_EGL_RENDER_NODE',
            'EGL_MESA_device_software',
            'EGL_OPENGL_API',
            'GL_ARB_texture_barrier',
            'GL_NV_texture_barrier',
            'r350_gl_plat_open_any',
            'r350_gl_makecurrent',
            'r350_gl_done',
            'r350_gl_plat_release',
        ):
            self.assertIn(sym, text, sym)

    def test_required_features_in_lock(self):
        for feat in (
            'g5-runtime-1',
            'g5-qemu-11.1-1',
            'g5-firmware-1',
            'g5-ati-r350-egl-1',
            'display-retroboot',
            'display-cursor-1',
        ):
            self.assertIn(feat, LOCK['features'])


if __name__ == '__main__':
    unittest.main()
