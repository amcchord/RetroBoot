"""RetroBoot x86 (QEMU 11.0.2) source lock, device contracts, and firmware tests."""
import hashlib
import json
import re
import runpy
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
X86 = json.loads((ROOT / 'emulator/manifests/x86.lock.json').read_text())
PPC = json.loads((ROOT / 'emulator/manifests/sources.lock.json').read_text())


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def touched(rel: str) -> list[str]:
    return re.findall(r'^\+\+\+ b/(\S+)', (ROOT / rel).read_text(), re.M)


def patch_file(patch_text: str, name: str) -> str:
    m = re.search(
        r'^diff --git a/' + re.escape(name) + r' b/.*?\n@@ -0,0 \+1,\d+ @@\n(.*?)(?=^diff --git |\Z)',
        patch_text, re.S | re.M,
    )
    if not m:
        raise AssertionError(f'{name} not created by patch')
    return ''.join(ln[1:] + '\n' for ln in m[1].splitlines() if ln.startswith('+'))


class X86Sources(unittest.TestCase):
    def test_same_pins_as_powerpc_lock(self):
        self.assertEqual(X86['classicmac'], PPC['classicmac'])
        self.assertEqual(X86['qemu'], PPC['qemu'])
        self.assertEqual(X86['target_list'], 'i386-softmmu')
        self.assertEqual(X86['package'], 'linux-x86')
        self.assertEqual(X86['package_revision'], 'r9')

    def test_shared_patches_match_ppc_and_all_hashes_valid(self):
        ppc = {e['path']: e['sha256'] for e in PPC['retroboot_patches']}
        for e in X86['retroboot_patches']:
            p = ROOT / e['path']
            self.assertTrue(p.is_file(), e['path'])
            self.assertEqual(sha(p), e['sha256'], e['path'])
            self.assertEqual(sorted(e['files']), sorted(set(touched(e['path']))), e['path'])
            if e.get('shared_with_ppc'):
                self.assertEqual(ppc[e['path']], e['sha256'], e['path'])
        for e in PPC['retroboot_patches']:
            self.assertEqual(sha(ROOT / e['path']), e['sha256'], e['path'])

    def test_native_radeon_series(self):
        patches = X86['x86_64_display_patches']
        shared = [{'path': e['path'], 'sha256': e['sha256']} for e in PPC['retroboot_patches']
                  if any(f.startswith('hw/display/ati') for f in e['files'])]
        self.assertEqual(patches[:-1], shared)
        self.assertEqual(patches[-1]['path'], 'emulator/patches/retroboot-win9x-radeon.patch')
        for entry in patches:
            self.assertEqual(sha(ROOT / entry['path']), entry['sha256'])
            self.assertTrue(any(f.startswith('hw/display/') for f in touched(entry['path'])))
        self.assertNotIn('win9x-radeon-1', X86['features'])

    def test_pc_radeon_console_refresh_files(self):
        prepare = runpy.run_path(str(ROOT / 'emulator/x86/prepare_x86_sources.py'))
        options = prepare['display_patch_options']
        patches = X86['x86_64_display_patches']
        for shared in patches[:-1]:
            self.assertEqual(options(shared['path']), ('--include=hw/display/*',))
        pc = patches[-1]['path']
        other = {f for f in touched(pc) if not f.startswith('hw/display/')}
        self.assertEqual(other, {'ui/console.c', 'include/ui/console.h',
                                 'ui/retroboot.c', 'include/ui/surface.h',
                                 'include/ui/retroboot-frame.h'})
        expected = {'--include=' + f for f in other}
        self.assertEqual(set(options(pc)), expected | {'--include=hw/display/*'})

    def test_x86_patches_carry_canonical_sources(self):
        wheel = (ROOT / 'emulator/patches/retroboot-x86-wheel.patch').read_text()
        for path in ('hw/misc/rb_wheel.c', 'include/hw/misc/rb_wheel.h'):
            self.assertEqual(patch_file(wheel, path),
                             (ROOT / 'emulator/x86' / path.replace('/', '_')).read_text())

        bat = (ROOT / 'emulator/patches/retroboot-x86-battery.patch').read_text()
        self.assertEqual(
            patch_file(bat, 'hw/misc/rb_battery.c'),
            (ROOT / 'emulator/x86/hw_misc_rb_battery.c').read_text(),
        )
        self.assertEqual(
            patch_file(bat, 'include/hw/misc/rb_battery.h'),
            (ROOT / 'emulator/x86/include_hw_misc_rb_battery.h').read_text(),
        )

        wifi = (ROOT / 'emulator/patches/retroboot-x86-wifi-pci.patch').read_text()
        self.assertEqual(
            patch_file(wifi, 'hw/net/rb_wifi_pci.c'),
            (ROOT / 'emulator/x86/hw_net_rb_wifi_pci.c').read_text(),
        )
        self.assertEqual(
            patch_file(wifi, 'include/hw/net/rb_wifi_pci.h'),
            (ROOT / 'emulator/x86/include_hw_net_rb_wifi_pci.h').read_text(),
        )

        v2 = (ROOT / 'emulator/patches/retroboot-x86-voodoo2.patch').read_text()
        for src, dst in (
            ('emulator/x86/hw_display_voodoo2.c', 'hw/display/voodoo2.c'),
            ('emulator/x86/hw_display_voodoo2_gl.c', 'hw/display/voodoo2_gl.c'),
            ('emulator/x86/hw_display_voodoo2_gl.h', 'hw/display/voodoo2_gl.h'),
            ('emulator/x86/include_hw_display_voodoo2.h', 'include/hw/display/voodoo2.h'),
        ):
            self.assertEqual(patch_file(v2, dst), (ROOT / src).read_text(), src)

        disp = (ROOT / 'emulator/patches/retroboot-x86-display-resize.patch').read_text()
        self.assertEqual(
            patch_file(disp, 'hw/misc/rb_display.c'),
            (ROOT / 'emulator/x86/hw_misc_rb_display.c').read_text(),
        )
        self.assertEqual(
            patch_file(disp, 'include/hw/misc/rb_display.h'),
            (ROOT / 'emulator/x86/include_hw_misc_rb_display.h').read_text(),
        )

    def test_x87_header(self):
        patch = (ROOT / 'emulator/patches/retroboot-x86-x87.patch').read_text()
        self.assertEqual(patch_file(patch, 'target/i386/tcg/rb-x87.h'),
                         (ROOT / 'emulator/x86/target_i386_tcg_rb-x87.h').read_text())

    def test_firmware_and_asl_contracts(self):
        sb = X86['seabios']
        self.assertEqual(sha(ROOT / sb['patch']), sb['patch_sha256'])
        sb_txt = (ROOT / sb['patch']).read_text()
        for needle in ('RBAT_IOBASE', 'apm_shutdown', 'handle_15530a', 'handle_15530b', 'handle_155310',
                       'etc/show-boot-menu', 'RetroBoot'):
            self.assertIn(needle, sb_txt, needle)

        asl_path = ROOT / X86['acpi']['asl']
        self.assertEqual(sha(asl_path), X86['acpi']['asl_sha256'])
        asl = asl_path.read_text()
        for needle in ('ACPI0003', 'PNP0C0A', 'Device (AC0)', 'Device (BAT0)',
                       '0x5300', 'Method (_E00'):
            self.assertIn(needle, asl, needle)

    def test_voodoo2_egl_and_device_contracts(self):
        gl_c = (ROOT / 'emulator/x86/hw_display_voodoo2_gl.c').read_text()
        for sym in ('libEGL.so.1', 'libOpenGL.so.0', 'libGLESv2.so.2',
                    'EGL_PLATFORM_DEVICE_EXT', 'RETROBOOT_EGL_RENDER_NODE',
                    'RETROBOOT_ALLOW_SW_GL', 'EGL_MESA_device_software',
                    'EGL_OPENGL_API', 'EGL_OPENGL_ES_API', 'v2_renderer_is_sw'):
            self.assertIn(sym, gl_c, sym)

        v2_c = (ROOT / 'emulator/x86/hw_display_voodoo2.c').read_text()
        v2_h = (ROOT / 'emulator/x86/include_hw_display_voodoo2.h').read_text()
        for sym in ('0x121a', '0x0002'):
            self.assertIn(sym, v2_h, sym)
        for sym in ('VOODOO2_VENDOR_ID', 'VOODOO2_DEVICE_ID',
                    'DEFINE_PROP_ON_OFF_AUTO("gl"',
                    'gl-stats', 'x-accel-stats', 'qemu_console_set_passthrough'):
            self.assertIn(sym, v2_c, sym)

    def test_wifi_and_battery_contracts(self):
        wifi_c = (ROOT / 'emulator/x86/hw_net_rb_wifi_pci.c').read_text()
        for sym in ('0x11c1', '0xab20', '0x1260', '0x3873',
                    r'\"type\":\"hello\"', r'\"type\":\"state\"',
                    r'\"type\":\"scan\"', r'\"type\":\"join\"', r'\"type\":\"leave\"'):
            self.assertIn(sym, wifi_c, sym)

        bat_c = (ROOT / 'emulator/x86/hw_misc_rb_battery.c').read_text()
        for sym in ('0x5300', 'RB_BATTERY_MAGIC', 'acpi_send_event',
                    'qemu_system_shutdown_request',
                    r'\"type\":\"hello\"', '!strcmp(type, "battery")',
                    '!strcmp(type, "wake")'):
            self.assertIn(sym, bat_c, sym)

        disp_c = (ROOT / 'emulator/x86/hw_misc_rb_display.c').read_text()
        disp_h = (ROOT / 'emulator/x86/include_hw_misc_rb_display.h').read_text()
        for sym in ('TYPE_RB_DISPLAY', '0x5242', '0x5310'):
            self.assertIn(sym, disp_h, sym)
        for sym in ('host-resize-request', 'TYPE_VOODOO2', 'passthrough_active'):
            self.assertIn(sym, disp_c, sym)

    def test_build_script_and_features(self):
        build_sh = (ROOT / 'emulator/scripts/build-linux-x86.sh').read_text()
        for needle in ('--target-list=i386-softmmu', '--enable-werror',
                       '--audio-drv-list=alsa', '--enable-slirp',
                       '--enable-vnc', '--enable-virtfs',
                       'verify_package_x86.py', 'package_manifest_x86.py'):
            self.assertIn(needle, build_sh, needle)
        for feat in ('display-retroboot', 'display-idle-refresh',
                     'display-relative-pointer', 'tcg-notdirty-fast',
                     'tcg-hot-data-pages', 'x86-voodoo2-1',
                     'x86-voodoo2-egl-1', 'x86-wifi-pci-1',
                     'x86-battery-1', 'x86-seabios-quiet-apm-1',
                     'x86-acpi-battery-1', 'rb-display-1', 'rb-wheel-1', 'x86-es1370-subword-1',
                     'x86-irq-poll-1'):
            self.assertIn(feat, X86['features'])


if __name__ == '__main__':
    unittest.main()
