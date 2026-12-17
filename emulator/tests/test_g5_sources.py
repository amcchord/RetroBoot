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
        vga = json.loads((ROOT / 'emulator/manifests/osx.lock.json').read_text())['ndrv_build']
        for key in ('bytes', 'sha256'):
            self.assertEqual(LOCK['firmware']['qemu_vga.ndrv'][key], vga[key])
        self.assertIn('macosx-vga-edid-1', LOCK['features'])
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
            'libOpenGL.so.0',
            'libGL.so.1',
            'EGL_PLATFORM_DEVICE_EXT',
            'RETROBOOT_EGL_RENDER_NODE',
            'RETROBOOT_ALLOW_SW_GL',
            'EGL_MESA_device_software',
            'EGL_OPENGL_API',
            'GL_ARB_texture_barrier',
            'GL_NV_texture_barrier',
            'share_ctx',
            'r350_gl_plat_open_any',
            'r350_gl_makecurrent',
            'r350_gl_done',
            'r350_gl_plat_release',
        ):
            self.assertIn(sym, text, sym)

    def test_r350_ati_fixes_edid_preservation_and_1280x800(self):
        text = (ROOT / 'emulator/g5/classicmac-g5-ati-fixes.patch').read_text()
        for sym in (
            'ati_r350_edid_write_dtd',
            'ati_r350_edid_update_range',
            '0x0c, 0x09, 0x01, 0x03',
            '0x31, 0x6b, 0x80, 0x81, 0x00',
            '0x78, 0x11, 0x00, 0x0a',
            '0xd8, 0x1b, 0x00, 0xa0',
            'std_modes',
            '{ 1280, 800, 0 }',
            's->edid[20] = 0x80;',
        ):
            self.assertIn(sym, text, sym)

    def test_r350_perf_patch_fixes_and_guards(self):
        text = (ROOT / 'emulator/g5/retroboot-g5-ati-r350-perf.patch').read_text()
        for sym in (
            'R350_GL_PROGSLOTS 128',
            'gl-color-resident',
            'ati_r350_cguard_arm',
            'ati_r350_gl_clear',
            'R300_PM4_OPCODE_CLEAR_CMASK',
            'R300_RB3D_COLOR_CLEAR_VALUE',
            'ati_r350_crtc_span',
            'gl_flush_acc',
            'R350_GLCB_ARGB8888',
            'R350_GLCB_RGB565',
            'R350_GLCB_ARGB1555',
            'R350_GLCB_ARGB4444',
            'r300_gl_cbfmt',
            'gl_res_fmt',
            'gl_res_bpp',
        ):
            self.assertIn(sym, text, sym)

    def test_rv100_egl_patch_se_and_cli_contract(self):
        text = (ROOT / 'emulator/g5/retroboot-g5-ati-rv100-egl.patch').read_text()
        for sym in (
            'libEGL.so.1',
            'libGLESv2.so.2',
            'RETROBOOT_EGL_RENDER_NODE',
            'RETROBOOT_ALLOW_SW_GL',
            'ati_glr_new',
            'ati_3d_gl_init',
            'ati_3d_gl_stats',
            'ati_3d_gl_fill',
            'gl-stats',
            'x-accel-stats',
            'ON_OFF_AUTO_OFF',
            '0x0c, 0x09, 0x01, 0x03',
            '0x31, 0x6b, 0x80, 0x81, 0x00',
            '0x78, 0x11, 0x00, 0x0a',
            '0xd8, 0x1b, 0x00, 0xa0',
            'ATI_TEX_SLOTS',
            'ati_glr_tex_reset',
            'tex_evictions',
        ):
            self.assertIn(sym, text, sym)
        self.assertNotIn('R100_GL_TEXC_BITS', text)
        self.assertNotIn('MAX_TEXTURES', text)

    def test_r350_ptolemy_patch_contract(self):
        text = (ROOT / 'emulator/g5/retroboot-g5-r350-ptolemy-fixes.patch').read_text()
        for sym in (
            'd->blend ? ((bl >> R300_BLEND_DISCARD_SHIFT) & 7) : 0',
            'R300_TX_SEL_ONE',
            'tx_reg_en',
            'tx_absent',
            'u_txabsent',
        ):
            self.assertIn(sym, text, sym)

    def test_required_features_in_lock(self):
        for feat in (
            'g5-runtime-1',
            'g5-qemu-11.1-1',
            'g5-firmware-1',
            'g5-ati-r350-egl-1',
            'g5-ati-rv100-egl-1',
            'g5-ati-r350-ptolemy-1',
            'g5-ati-rv100-tex-eviction-1',
            'display-retroboot',
            'display-cursor-1',
        ):
            self.assertIn(feat, LOCK['features'])
        self.assertEqual(LOCK.get('package_revision'), 'r5')
        build_sh = (ROOT / 'emulator/scripts/build-g5-linux.sh').read_text()
        self.assertIn('linux-ppc64-g5-r5', build_sh)


if __name__ == '__main__':
    unittest.main()
