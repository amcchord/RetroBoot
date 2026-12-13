"""The emulated ATI Radeon R100 (research/gfx, experimental) is pinned last in
the series, touches only the ati-vga device, adds no link dependency, and the
firmware's changes apply only to that card: with the option off (std-VGA) the
device tree is the recorded card-off tree."""
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT / 'emulator/manifests/sources.lock.json').read_text())
EVICTION = 'emulator/patches/classicmac-texture-eviction.patch'
RENDER_TEXTURE = 'emulator/patches/retroboot-ati-render-texture.patch'
TEX_ALPHA = 'emulator/patches/retroboot-ati-tex-alpha.patch'
QEMU_PATCH = 'emulator/patches/retroboot-ati-r100.patch'
OPENBIOS = 'emulator/openbios/retroboot-ati-radeon.patch'
# fewer synchronous readbacks of 3D output, each with an x- switch (default on)
READBACK_PATCHES = (
    'emulator/patches/retroboot-ati-wait-until-idle.patch',
    'emulator/patches/retroboot-ati-2d-sync-range.patch',
    'emulator/patches/retroboot-ati-track-retire.patch',
    'emulator/patches/retroboot-ati-gl-present.patch',
    'emulator/patches/retroboot-ati-lazy-readback.patch',
)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def added(name):
    return [ln[1:] for ln in (ROOT / name).read_text().splitlines() if ln.startswith('+') and not ln.startswith('+++')]


def touched(name):
    return [ln.split()[2][2:] for ln in (ROOT / name).read_text().splitlines() if ln.startswith('diff --git')]


class ATISources(unittest.TestCase):
    def test_osx_agp_is_a_pinned_opt_in_extension(self):
        name = 'emulator/patches/retroboot-macosx-agp.patch'
        entry = next(e for e in LOCK['retroboot_patches'] if e['path'] == name)
        self.assertEqual(entry['sha256'], sha(ROOT/name))
        self.assertEqual(set(entry['files']), set(touched(name)))
        self.assertEqual(set(entry['files']), {'hw/pci-host/uninorth.c',
                         'include/hw/pci-host/uninorth.h', 'hw/display/ati.c',
                         'hw/display/ati_int.h'})
        code = '\n'.join(added(name))
        self.assertIn('DEFINE_PROP_BOOL("x-agp-compat", UNINHostState, agp_compat, false)', code)
        self.assertIn('DEFINE_PROP_BOOL("x-agp", ATIVGAState, agp, false)', code)
        self.assertIn('devfn == s->agp_devfn', code)
        self.assertIn('entry.perm = IOMMU_NONE', code)

    def test_texture_eviction(self):
        """Device-owned 1,024-slot LRU texture table preventing >1,024-texture
        eviction residency blackout (ClassicMac #55)."""
        series = [e['path'] for e in LOCK['retroboot_patches']]
        self.assertEqual(series.index(EVICTION),
                         series.index('emulator/patches/classicmac-texture-swap.patch') + 1)
        self.assertEqual(series.index(TEX_ALPHA), series.index(EVICTION) + 1)
        entry = next(e for e in LOCK['retroboot_patches'] if e['path'] == EVICTION)
        self.assertEqual(entry['sha256'], sha(ROOT / EVICTION))
        self.assertEqual(sorted(entry['files']), sorted(touched(EVICTION)))
        for f in entry['files']:
            self.assertTrue(f.startswith('hw/display/ati'), f)
        code = '\n'.join(added(EVICTION))
        self.assertIn('ATI_TEX_SLOTS', code)
        self.assertIn('ATITexDesc', code)
        self.assertIn('ATITexSlot', code)

    def test_texture_alpha(self):
        """ALPHA_IN_MAP and ALPHA_MASK_ENABLE as the chip uses them, in the
        card's files only, behind a switch whose off position is the old
        sampling."""
        entry = next(e for e in LOCK['retroboot_patches'] if e['path'] == TEX_ALPHA)
        self.assertEqual(entry['sha256'], sha(ROOT / TEX_ALPHA))
        self.assertEqual(sorted(entry['files']), sorted(touched(TEX_ALPHA)))
        for f in entry['files']:
            self.assertTrue(f.startswith('hw/display/ati'), f)
        code = '\n'.join(added(TEX_ALPHA))
        self.assertIn('DEFINE_PROP_BOOL("x-tex-alpha", ATIVGAState, tex_alpha, true)', code)
        self.assertIn('if (s->tex_alpha) {', code)                     # the off position
        self.assertIn('tu->opaque = !(fmt & (1u << 6));', code)        # ALPHA_IN_MAP
        self.assertIn('tu->alpha_mask = fmt & (1u << 28);', code)      # ALPHA_MASK_ENABLE
        self.assertIn('T[u].a < amask[u]) discard;', code)

    def test_readback_patches_pinned_switchable_and_card_only(self):
        """In order after the card's patches, only the card's files, each
        behind a default-on switch whose off position is the old behaviour."""
        series = [e['path'] for e in LOCK['retroboot_patches']]
        for a, b in zip(READBACK_PATCHES, READBACK_PATCHES[1:]):
            self.assertEqual(series.index(a) + 1, series.index(b))
        self.assertEqual(series.index(READBACK_PATCHES[0]), series.index(TEX_ALPHA) + 1)
        for name in READBACK_PATCHES:
            entry = next(e for e in LOCK['retroboot_patches'] if e['path'] == name)
            self.assertEqual(entry['sha256'], sha(ROOT / name))
            self.assertEqual(sorted(entry['files']), sorted(touched(name)))
            for f in entry['files']:
                self.assertTrue(f.startswith('hw/display/ati'), f)
        code = '\n'.join(added('emulator/patches/retroboot-ati-wait-until-idle.patch'))
        self.assertIn('DEFINE_PROP_BOOL("x-wait-until-idle", ATIVGAState, wait_until_idle, true)', code)
        self.assertIn('case WAIT_UNTIL:', code)
        self.assertIn('if (ati_is_radeon(s)) {', code)
        code = '\n'.join(added('emulator/patches/retroboot-ati-2d-sync-range.patch'))
        self.assertIn('DEFINE_PROP_BOOL("x-2d-sync-range", ATIVGAState, sync2d_range, true)', code)
        self.assertIn('ati_3d_sync(s, ATI_SYNC_2D);', code)
        self.assertIn('void ati_3d_sync_vram(ATIVGAState *s, const uint64_t (*r)[2], int n)', code)
        code = '\n'.join(added('emulator/patches/retroboot-ati-track-retire.patch'))
        self.assertIn('DEFINE_PROP_BOOL("x-track-retire", ATIVGAState, track_retire, true)', code)
        self.assertIn('if (!s->track_retire) {', code)
        code = '\n'.join(added('emulator/patches/retroboot-ati-gl-present.patch'))
        self.assertIn('DEFINE_PROP_BOOL("x-gl-present", ATIVGAState, gl_present, true)', code)
        self.assertIn('!s->gl_present', code)
        self.assertIn('ati_glr_target_read_async(t->r, &f->img, f->snap)', code)
        code = '\n'.join(added('emulator/patches/retroboot-ati-lazy-readback.patch'))
        self.assertIn('DEFINE_PROP_BOOL("x-lazy-readback", ATIVGAState, lazy_readback, true)', code)
        self.assertIn('if (why == ATI_SYNC_STATUS && s->lazy_readback) {', code)
        self.assertIn('memory_region_add_subregion_overlap(&s->vga.vram, 0, &t->trap_mr[i], 1);', code)
        self.assertIn('track_readback(s, &t->track[i]);     /* may drop the BQL */', code)

    def test_render_texture_patch(self):
        series = LOCK['retroboot_patches']
        paths = [e['path'] for e in series]
        i = paths.index(RENDER_TEXTURE)
        self.assertEqual(paths[i - 1], READBACK_PATCHES[-1])
        self.assertEqual(series[i]['sha256'], sha(ROOT / RENDER_TEXTURE))
        self.assertEqual(sorted(series[i]['files']), sorted(touched(RENDER_TEXTURE)))
        self.assertTrue(all(f.startswith('hw/display/ati') for f in series[i]['files']))

    def test_pinned_last_and_hashes(self):
        series = LOCK['retroboot_patches']
        i = [e['path'] for e in series].index(QEMU_PATCH)
        # Later patches (relative pointer, hot data pages) never touch the card's files.
        ati_files = set(series[i]['files'])
        self.assertFalse([e['path'] for e in series[i + 1:]
                          if ati_files & set(e['files']) and
                          e['path'] not in (EVICTION, TEX_ALPHA, RENDER_TEXTURE, *READBACK_PATCHES,
                                            'emulator/patches/retroboot-macosx-agp.patch',
                                            'emulator/patches/classicmac-texture-swap.patch',
                                            'emulator/pippin/qemu-pippin-build.patch',
                                        'emulator/oldworld/qemu-oldworld-build.patch')])
        self.assertEqual(series[i]['sha256'], sha(ROOT / QEMU_PATCH))
        self.assertEqual(sorted(series[i]['files']), sorted(touched(QEMU_PATCH)))
        ob = LOCK['firmware_build']['openbios']['retroboot']['patches']
        self.assertEqual(ob[-1]['path'], OPENBIOS)
        self.assertEqual(ob[-1]['sha256'], sha(ROOT / OPENBIOS))

    def test_only_the_ati_device(self):
        for f in touched(QEMU_PATCH):
            self.assertTrue(f.startswith('hw/display/ati') or f in ('hw/display/meson.build',
                                                                    'hw/display/trace-events'), f)
        text = (ROOT / QEMU_PATCH).read_text()
        meson_hunk = text[text.index('diff --git a/hw/display/meson.build'):]
        meson_hunk = meson_hunk[:meson_hunk.index('diff --git', 10)]
        plus = '\n'.join(ln for ln in meson_hunk.splitlines() if ln.startswith('+'))
        for f in ('ati_cp.c', 'ati_3d.c', 'ati_glr.c', 'ati_gl.c'):
            self.assertIn(f, plus)
        # no new link dependency: host GL is dlopen()ed when the card is realized
        self.assertNotIn('dependency(', plus)
        gl = '\n'.join(added(QEMU_PATCH))
        self.assertIn('dlopen', gl)
        self.assertIn('libEGL.so.1', gl)
        self.assertIn('EGL_PLATFORM_SURFACELESS_MESA', gl)

    def test_r100_model_and_defaults(self):
        code = '\n'.join(added(QEMU_PATCH))
        self.assertIn('{ "r100", PCI_DEVICE_ID_ATI_RADEON_QD }', code.replace('0x5144', 'PCI_DEVICE_ID_ATI_RADEON_QD'))
        self.assertIn('#define PCI_DEVICE_ID_ATI_RADEON_QD 0x5144', code)
        self.assertIn('DEFINE_PROP_UINT32("x-debug", ATIVGAState, debug, 0)', code)
        self.assertIn('"x-accel-stats"', code)
        self.assertIn('RETROBOOT_ATI_3D', code)      # off switch for the host renderer

    def test_firmware_only_for_the_card(self):
        code = [ln.strip() for ln in added(OPENBIOS)]
        text = '\n'.join(code)
        self.assertIn('#define PCI_DEVICE_ID_ATI_RADEON_QD      0x5144', text)
        self.assertIn('NULL, "ATY,Rage6p", "ATY,Rage6p", "ATY,Rage6p\\0",', text)
        # every register write and the driver property removal sit behind is_ati_radeon()
        self.assertEqual(text.count('if (is_ati_radeon(config)) {'), 2)
        self.assertNotIn('fw_cfg', text)
        dt = LOCK['firmware_build']['openbios']['retroboot']['device_tree']
        self.assertEqual(dt['ati_off_sha256'], dt['card_off_sha256'])
        self.assertTrue(dt['ati_off_equals_card_off'])
        self.assertTrue(dt['ati_pmu_off_equals_pmu_off'])

    def test_edid_modes(self):
        """The monitor's EDID is built again at realize, after xres/yres are set, so ATI's
        driver offers the Mac screen hostd asks for (feature ati-edid-modes)."""
        code = '\n'.join(added(QEMU_PATCH))
        self.assertIn('qemu_edid_generate(s->i2cddc.edid_blob, sizeof(s->i2cddc.edid_blob),', code)
        manifest = (ROOT / 'emulator/scripts/package_manifest.py').read_text()
        self.assertIn("'ati-edid-modes'", manifest)
        self.assertIn("'qemu_edid_generate(s->i2cddc.edid_blob'", manifest)
        verify = (ROOT / 'emulator/scripts/verify_package.py').read_text()
        self.assertIn("checks['ati_edid_modes']='pass'", verify)
        self.assertIn("'--edid-only'", verify)

    def test_package_feature_and_verification(self):
        manifest = (ROOT / 'emulator/scripts/package_manifest.py').read_text()
        self.assertIn("'ati-r100-1'", manifest)
        verify = (ROOT / 'emulator/scripts/verify_package.py').read_text()
        self.assertIn("output('-device','ati-vga,help')", verify)
        self.assertIn("b'ATY,Rage6p'", verify)


if __name__ == '__main__':
    unittest.main()
