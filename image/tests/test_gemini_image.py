"""Gemini PDA image configuration (image/gemini/): static checks, no build."""
import configparser
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

IMAGE = pathlib.Path(__file__).resolve().parents[1]
GEMINI = IMAGE / 'gemini'
ROOTFS = GEMINI / 'rootfs'


def packages(name, board=GEMINI):
    return {l.strip() for l in (board / 'config' / name).read_text().splitlines() if l.strip() and not l.startswith('#')}


def conf(key):
    return [l.split('=', 1)[1] for l in (GEMINI / 'config' / 'gemini.conf').read_text().splitlines() if l.startswith(key + '=')]


class PackagesTest(unittest.TestCase):
    def test_no_boot_pieces(self):
        common = packages('packages.common')
        for p in common | packages('packages.debug') | packages('packages.product'):
            self.assertFalse(re.match(r'(linux-image|raspi-|grub|initramfs-tools|efibootmgr|.*microcode|sddm|plasma|calamares|labwc)', p), p)

    def test_rpi_userspace_kept(self):
        # Everything the Pi installs except its boot pieces and its Wi-Fi/Bluetooth firmware.
        pi_only = {'linux-image-rpi-v8', 'raspi-firmware', 'firmware-brcm80211', 'bluez-firmware', 'initramfs-tools',
                   'firmware-mediatek', 'firmware-realtek', 'firmware-misc-nonfree'}
        self.assertEqual(packages('packages.common', IMAGE / 'rpi') - pi_only - packages('packages.common'), set())

    def test_device_tools(self):
        common = packages('packages.common')
        for p in ('e2fsprogs', 'network-manager', 'wpasupplicant', 'iw', 'alsa-utils', 'gpiod', 'busybox',
                  'systemd-zram-generator', 'bluez'):
            self.assertIn(p, common)
        self.assertIn('openssh-server', packages('packages.debug'))
        self.assertNotIn('openssh-server', common | packages('packages.product'))


class UpstreamPinsTest(unittest.TestCase):
    def test_pinned_commits_and_hashes(self):
        self.assertEqual(conf('gemini_nixos_commit'), ['6a172f513ba8c4f7d00e4be6a954858e238fa12c'])
        self.assertEqual(conf('gemini_debian_commit'), ['355bc5a8e9179af67914b0b883229ff3b33429d3'])
        files = conf('upstream_file')
        self.assertGreaterEqual(len(files), 5)
        for f in files:
            dest, path, sha = f.split('|')
            self.assertTrue(dest.startswith('/usr/lib/'), dest)
            self.assertRegex(sha, r'^[0-9a-f]{64}$')
            self.assertNotIn('WIFI_factory', path)    # never another unit's Wi-Fi record
        dests = {f.split('|')[0] for f in files}
        for fw in ('WMT_SOC.cfg', 'ROMv3_patch_1_0_hdr.bin', 'ROMv3_patch_1_1_hdr.bin', 'WIFI_RAM_CODE_6797'):
            self.assertIn(f'/usr/lib/firmware/{fw}', dests)

    def test_nothing_upstream_in_git(self):
        # No unlicensed upstream file is vendored: only RetroBoot's own sources live here.
        names = {p.name for p in GEMINI.rglob('*') if p.is_file()}
        for n in ('battery-guard.sh', 'WIFI_RAM_CODE_6797', 'WMT_SOC.cfg', 'gemini-wifi-nvram', 'wifi-internal',
                  'gemini-audio', 'WIFI_factory.bin'):
            self.assertNotIn(n, names)


class RootfsTest(unittest.TestCase):
    def unit(self, name):
        c = configparser.RawConfigParser(strict=False)
        c.optionxform = str
        c.read(ROOTFS / 'usr/lib/systemd/system' / name)
        return c

    def test_units_point_at_shipped_scripts(self):
        for u in (ROOTFS / 'usr/lib/systemd/system').glob('retroboot-gemini-*'):
            for line in u.read_text().splitlines():
                m = re.match(r'Exec\w*=-?(/usr/lib/retroboot/gemini/[\w-]+)', line)
                if m:
                    self.assertTrue((ROOTFS / m.group(1).lstrip('/')).is_file(), m.group(1))

    def test_boot_ok_comes_after_multi_user(self):
        c = self.unit('retroboot-gemini-boot-ok.service')
        self.assertEqual(c.get('Unit', 'DefaultDependencies'), 'no')     # else ordered before its own target
        self.assertIn('multi-user.target', c.get('Unit', 'After'))
        self.assertIn('retroboot-hostd.service', c.get('Unit', 'After'))

    def test_wifi_is_off_the_boot_path(self):
        # Nothing waits for the ~15 s Wi-Fi bring-up: no Before= on NetworkManager, hostd or bluetooth.
        for name in ('retroboot-gemini-wifi.service', 'retroboot-gemini-bt.service'):
            c = self.unit(name)
            self.assertFalse(c.has_option('Unit', 'Before'), name)
        self.assertIn('drm', (ROOTFS / 'etc/modules-load.d/retroboot-gemini.conf').read_text().split())

    def test_wdt_unit_never_enabled(self):
        self.assertFalse(self.unit('retroboot-gemini-wdt-reboot.service').has_section('Install'))

    def test_usb0_profile(self):
        text = (ROOTFS / 'usr/lib/NetworkManager/system-connections/retroboot-usb0.nmconnection').read_text()
        self.assertIn('address1=@USB0_ADDRESS@', text)
        self.assertIn('never-default=true', text)
        self.assertEqual(conf('usb0_address'), ['10.15.19.82/24'])

    def test_data_layout_condition_reset(self):
        text = (ROOTFS / 'etc/systemd/system/retroboot-data-layout.service.d/50-gemini.conf').read_text()
        self.assertIn('ConditionPathIsMountPoint=\n', text)

    def test_scripts_parse(self):
        for p in sorted((ROOTFS / 'usr/lib/retroboot/gemini').iterdir()) + [GEMINI / 'installer/gemini-install.sh.in']:
            if not p.is_file():   # e.g. a local __pycache__
                continue
            first = p.read_text().splitlines()[0]
            if 'python' in first:   # rb-gemini-typec
                compile(p.read_text(), str(p), 'exec')
                continue
            shell = 'bash' if 'bash' in first else 'sh'
            subprocess.run([shell, '-n', str(p)], check=True)
        for p in sorted((GEMINI / 'scripts').glob('*.sh')) + sorted((GEMINI / 'lab').glob('*.sh')) + [GEMINI / 'build.sh']:
            subprocess.run(['bash', '-n', str(p)], check=True)
        subprocess.run(['sh', '-n', str(GEMINI / 'initrd/init')], check=True)
        subprocess.run(['bash', '-n', str(GEMINI / 'initrd/tests/run-qemu-tests.sh')], check=True)


class PartLibTest(unittest.TestCase):
    """gemini-part.sh against a fake /sys/class/block (no root needed)."""

    def test_para_write_and_clear_on_a_file(self):
        lib = ROOTFS / 'usr/lib/retroboot/gemini/gemini-part.sh'
        with tempfile.TemporaryDirectory() as d:
            para = pathlib.Path(d) / 'para'
            para.write_bytes(b'\xff' * 4096)
            sh = f'. {lib}; rbg_para_write {para} boot-recovery && rbg_para_read {para}'
            out = subprocess.run(['sh', '-c', sh], capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(out.stdout.strip(), 'boot-recovery')
            data = para.read_bytes()
            self.assertEqual(data[:32], b'boot-recovery' + b'\0' * 19)
            self.assertEqual(data[32:], b'\xff' * (4096 - 32))   # nothing beyond the 32 bytes
            out = subprocess.run(['sh', '-c', f'. {lib}; rbg_para_clear {para}'], capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(para.read_bytes()[:32], b'\0' * 32)


class InstallerTemplateTest(unittest.TestCase):
    def test_placeholders_and_safety(self):
        text = (GEMINI / 'installer/gemini-install.sh.in').read_text()
        self.assertIn('@GEMINI_PART_LIB@', text)
        for k in ('VERSION', 'BUILD_ID', 'ROOTFS', 'BOOTIMG', 'BOOTIMG_SHA256', 'COUNTER_FILE', 'PART_BOOT', 'PART_PARA',
                  'PART_LINUX'):
            self.assertIn(f'@{k}@', text)
        # it never names a partition by number, nor any partition other than boot/para/linux
        self.assertNotRegex(text, r'mmcblk\dp\d')
        for name in ('nvram', 'nvdata', 'recovery'):
            self.assertNotRegex(text, rf'rbg_part "?{name}')
        self.assertNotIn('local ', text)   # POSIX sh (dash on Gemian 9)

    def test_dispatch(self):
        text = (IMAGE / 'build.sh').read_text()
        self.assertLess(text.index('exec "$here/gemini/build.sh"'), text.index('require_root'))

    def test_installer_machine_id_fresh_and_keep_data(self):
        import os

        text = (GEMINI / 'installer/gemini-install.sh.in').read_text()
        self.assertIn('valid_machine_id_file', text)
        self.assertIn('gen_machine_id', text)
        self.assertIn('$new/etc/machine-id', text)
        self.assertIn('$new/var/lib/NetworkManager/', text)
        self.assertNotIn('local ', text)

        # Extract valid_machine_id_file + gen_machine_id and run under POSIX sh.
        fns = text[text.index('valid_machine_id_file()'):text.index('do_install()')]
        with tempfile.TemporaryDirectory() as d:
            uuid_src = pathlib.Path(d) / 'uuid'
            cur = pathlib.Path(d) / 'cur'
            new = pathlib.Path(d) / 'new'
            for p in (cur / 'etc', new / 'etc', new / 'var/lib/dbus', new / 'var/lib/NetworkManager'):
                p.mkdir(parents=True)
            uuid_src.write_text('12345678-90ab-cdef-1234-567890abcdef\n')
            (cur / 'etc/machine-id').write_text('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n')
            snippet = f'''
set -eu
die() {{ echo "$*" >&2; exit 1; }}
{fns}
KEEP_DATA=1
if [ "$KEEP_DATA" = 1 ] && valid_machine_id_file "{cur}/etc/machine-id"; then
  cp -f "{cur}/etc/machine-id" "{new}/etc/machine-id"
else
  gen_machine_id > "{new}/etc/machine-id"
fi
'''
            env = {**os.environ, 'RB_UUID_FILE': str(uuid_src)}
            subprocess.run(['sh', '-c', snippet], env=env, check=True)
            self.assertEqual((new / 'etc/machine-id').read_text(), 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n')

            # Invalid/zero/empty cur/etc/machine-id during --keep-data gets replaced cleanly.
            for bad in ('', 'uninitialized\n', '00000000000000000000000000000000\n'):
                (cur / 'etc/machine-id').write_text(bad)
                subprocess.run(['sh', '-c', snippet], env=env, check=True)
                self.assertEqual((new / 'etc/machine-id').read_text(), '1234567890abcdef1234567890abcdef\n')


@unittest.skipUnless(shutil.which('dash') or pathlib.Path('/bin/sh').exists(), 'no POSIX shell')
class BootOkTest(unittest.TestCase):
    def test_ssh_listen_detection(self):
        script = (ROOTFS / 'usr/lib/retroboot/gemini/rb-gemini-boot-ok').read_text()
        fn = script[script.index('ssh_listening()'):].split('\n}\n', 1)[0] + '\n}\n'
        with tempfile.TemporaryDirectory() as d:
            tcp = pathlib.Path(d) / 'tcp'
            tcp.write_text('  sl  local_address rem_address   st\n   0: 00000000:0016 00000000:0000 0A x\n')
            sh = fn.replace('/proc/net/tcp /proc/net/tcp6', str(tcp)) + 'ssh_listening'
            self.assertEqual(subprocess.run(['sh', '-c', sh]).returncode, 0)
            tcp.write_text('  sl  local_address rem_address   st\n   0: 00000000:0016 0100007F:1234 01 x\n')
            self.assertNotEqual(subprocess.run(['sh', '-c', sh]).returncode, 0)


class GeminiABSlotInitAndUpdateTest(unittest.TestCase):
    def test_initrd_slots_env_and_data_migration_helpers(self):
        init_text = (GEMINI / 'initrd/init').read_text()
        self.assertIn('RB_DATA_SUBDIR=retroboot-data', init_text)
        self.assertIn('RB_SLOTS_ENV=.retroboot-slots.env', init_text)
        self.assertIn('RB_SLOT=$RB_SLOT', init_text)
        self.assertIn('RB_TRIAL=$RB_TRIAL', init_text)

        fns = init_text[init_text.index('rb_slot_subdir()'):init_text.index('rb_resolve_in_root()')]
        fns = fns[:fns.index('# ---- Failure paths')]
        with tempfile.TemporaryDirectory() as d:
            mnt = pathlib.Path(d) / 'linux'
            tmp = pathlib.Path(d) / 'tmp'
            mnt.mkdir()
            tmp.mkdir()
            (mnt / 'retroboot/var/lib/retroboot/config').mkdir(parents=True)
            (mnt / 'retroboot/var/lib/retroboot/config/mark').write_text('ok\n')
            (mnt / 'retroboot/usr/sbin').mkdir(parents=True)
            (mnt / 'retroboot/sbin').symlink_to('usr/sbin')
            (mnt / 'retroboot/usr/sbin/init').write_text('#!/bin/sh\n')
            (mnt / 'retroboot/usr/sbin/init').chmod(0o755)
            (mnt / 'retroboot-b/usr/sbin').mkdir(parents=True)
            (mnt / 'retroboot-b/sbin').symlink_to('usr/sbin')
            (mnt / 'retroboot-b/usr/sbin/init').write_text('#!/bin/sh\n')
            (mnt / 'retroboot-b/usr/sbin/init').chmod(0o755)

            sh = f'''
set -eu
LINUX_MNT={mnt}
RB_SLOTS_ENV=.retroboot-slots.env
RB_DATA_SUBDIR=retroboot-data
RB_ROOT_SUBDIR=retroboot
RB_LINUX_DEV=/dev/fake
rb_log() {{ :; }}
rb_fallback() {{ echo "FALLBACK:$*" >&2; exit 1; }}
{fns.replace('/tmp/slots.env.new', str(tmp / 'slots.env.new'))}
rb_write_slots_env a b 1 0
rb_load_slots_env
echo "loaded:$RB_ENV_ACTIVE:$RB_ENV_NEXT:$RB_ENV_TRIES:$RB_ENV_OTHER_OK:$RB_ENV_SRC"
rb_prepare_data
[ -f "$LINUX_MNT/retroboot-data/config/mark" ]
[ -d "$LINUX_MNT/retroboot/var/lib/retroboot" ]
'''
            res = subprocess.run(['sh', '-c', sh], capture_output=True, text=True, check=True)
            self.assertIn('loaded:a:b:1:0:primary', res.stdout)
            env_bytes = (mnt / '.retroboot-slots.env').read_bytes()
            self.assertEqual(len(env_bytes), 1024)
            self.assertEqual(len((mnt / '.retroboot-slots.env.bak').read_bytes()), 1024)
            self.assertTrue(env_bytes.startswith(b'# GRUB Environment Block\n'))

            # Corrupt primary -> falls back to .bak
            (mnt / '.retroboot-slots.env').write_bytes(b'garbage')
            sh2 = f'''
set -eu
LINUX_MNT={mnt}
RB_SLOTS_ENV=.retroboot-slots.env
rb_log() {{ :; }}
{fns.replace('/tmp/slots.env.new', str(tmp / 'slots.env.new'))}
rb_load_slots_env
echo "fallback_load:$RB_ENV_ACTIVE:$RB_ENV_NEXT:$RB_ENV_TRIES:$RB_ENV_SRC"
'''
            res2 = subprocess.run(['sh', '-c', sh2], capture_output=True, text=True, check=True)
            self.assertIn('fallback_load:a:b:1:backup', res2.stdout)

    def test_installer_slots_env_helpers_and_ab_paths(self):
        text = (GEMINI / 'installer/gemini-install.sh.in').read_text()
        for needle in ('SLOT_B_DIR=/retroboot-b', 'DATA_DIR=/retroboot-data',
                       'SLOTS_ENV=/.retroboot-slots.env', 'write_slots_env a "" 0 0'):
            self.assertIn(needle, text)
        fns = text[text.index('slot_dir()'):text.index('para_state()')]
        with tempfile.TemporaryDirectory() as d:
            lfs = pathlib.Path(d) / 'lfs'
            lfs.mkdir()
            sh = f'''
set -eu
ROOT_DIR=/retroboot
SLOT_B_DIR=/retroboot-b
SLOTS_ENV=/.retroboot-slots.env
LFS={lfs}
die() {{ echo "$*" >&2; exit 1; }}
{fns}
write_slots_env b a 1 1
read_slots_env
echo "env:$ENV_ACTIVE:$ENV_NEXT:$ENV_TRIES:$ENV_OTHER_OK:$ENV_SRC:$(slot_dir a):$(slot_dir b)"
'''
            res = subprocess.run(['sh', '-c', sh], capture_output=True, text=True, check=True)
            self.assertIn('env:b:a:1:1:primary:/retroboot:/retroboot-b', res.stdout)
            self.assertEqual(len((lfs / '.retroboot-slots.env').read_bytes()), 1024)

    def test_make_update_gemini_and_build_wiring(self):
        spec = importlib.util.spec_from_file_location('make_update', IMAGE / 'scripts/make-update.py')
        mu = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mu)

        build_sh = (GEMINI / 'build.sh').read_text()
        self.assertIn('make-update.py', build_sh)
        self.assertIn('gemini_bootimg_sha256', build_sh)
        self.assertIn('"$out/update"', build_sh)

        with tempfile.TemporaryDirectory() as d:
            td = pathlib.Path(d)
            root = td / 'root'
            out = td / 'out'
            bin_dir = td / 'bin'
            bin_dir.mkdir()
            # Minimal fake mksquashfs that writes a deterministic file
            mks = bin_dir / 'mksquashfs'
            mks.write_text('#!/bin/sh\nprintf "sqfs-test" > "$2"\n')
            mks.chmod(0o755)

            (root / 'usr/lib/retroboot/gemini/boot').mkdir(parents=True)
            (root / 'usr/lib/retroboot/boot').mkdir(parents=True)
            (root / 'usr/lib/retroboot/hostd/retroboot/update').mkdir(parents=True)
            (root / 'usr/lib/retroboot/update/keys').mkdir(parents=True)
            (root / 'usr/lib/modules/6.6.157').mkdir(parents=True)
            (root / 'lib').mkdir(parents=True)
            (root / 'lib/modules').symlink_to('../usr/lib/modules')
            shutil.copy2(pathlib.Path(__file__).resolve().parents[2] / 'hostd/retroboot/update/tree.py',
                         root / 'usr/lib/retroboot/hostd/retroboot/update/tree.py')
            (root / 'usr/lib/retroboot/update/keys/test.pub').write_text('dummy\n')
            bootimg = root / 'usr/lib/retroboot/gemini/boot/boot.img'
            bootimg.write_bytes(b'ANDROID!testbootimg')
            boot_sha = hashlib.sha256(b'ANDROID!testbootimg').hexdigest()
            (root / 'usr/lib/retroboot/gemini/boot/kernel.json').write_text(json.dumps({'build_id': 'k1'}))
            (root / 'usr/lib/retroboot/release.json').write_text(json.dumps({
                'product': 'RetroBoot', 'version': '6.2.0', 'flavor': 'debug',
                'build_id': '6.2.0-gemini-20261211T000000Z-abcd1234', 'settings_schema': 1,
                'arch': 'arm64', 'board': 'gemini',
            }))
            boot_json = root / 'usr/lib/retroboot/boot/boot.json'
            boot_json.write_text(json.dumps({
                'board': 'gemini', 'arch': 'arm64', 'kernel_cmdline': 'gemini',
                'gemini_bootimg_sha256': boot_sha,
            }))

            self.assertEqual(mu.target_arch('auto', str(root), {'board': 'gemini'}), 'arm64')
            mu.audit(str(root))  # permits usr/lib/retroboot/gemini/boot/boot.img

            env = {**os.environ, 'PATH': f'{bin_dir}:{os.environ["PATH"]}'}
            subprocess.run([
                sys.executable, str(IMAGE / 'scripts/make-update.py'), 'build',
                str(root), str(boot_json), str(out),
                '--build-id', '6.2.0-gemini-20261211T000000Z-abcd1234',
                '--flavor', 'debug', '--version', '6.2.0',
            ], env=env, check=True)
            manifest = json.loads((out / 'manifest.json').read_text())
            self.assertEqual(manifest['board'], 'gemini')
            self.assertEqual(manifest['arch'], 'arm64')
            self.assertEqual(manifest['kernel']['cmdline'], 'gemini')
            self.assertEqual(manifest['boot']['gemini_bootimg_sha256'], boot_sha)
            self.assertTrue((out / 'root-files.json.gz').is_file())
            self.assertTrue((out / 'root.sqfs').is_file())


if __name__ == '__main__':
    unittest.main()
