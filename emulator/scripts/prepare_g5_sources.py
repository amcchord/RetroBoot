#!/usr/bin/env python3
"""Prepare and verify the Power Mac G5 (cat7/qemu 11.1.50) source tree."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / 'emulator/manifests/g5.lock.json'


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(*cmd: str) -> None:
    subprocess.run(list(cmd), check=True)


def clone(spec: dict, dest: Path) -> None:
    if (dest / '.git').exists():
        head = subprocess.check_output(['git', '-C', str(dest), 'rev-parse', 'HEAD'], text=True).strip()
        if head == spec['commit']:
            return
        raise SystemExit(f'{dest} is at {head}, expected {spec["commit"]}. Use a fresh build dir.')
    dest.parent.mkdir(parents=True, exist_ok=True)
    run('git', 'init', '-q', str(dest))
    run('git', '-C', str(dest), 'remote', 'add', 'origin', spec['url'])
    r = subprocess.run(['git', '-C', str(dest), 'fetch', '--depth', '1', 'origin', spec['commit']])
    if r.returncode != 0:
        run('git', '-C', str(dest), 'fetch', 'origin')
    run('git', '-C', str(dest), 'checkout', '-q', spec['commit'])
    if subprocess.check_output(['git', '-C', str(dest), 'rev-parse', 'HEAD'], text=True).strip() != spec['commit']:
        raise SystemExit(f'{dest} did not resolve to {spec["commit"]}')


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--work-dir', type=Path, default=ROOT / 'build/linux-g5')
    args = ap.parse_args()
    work = args.work_dir.resolve()
    if not work.is_relative_to(ROOT / 'build'):
        raise SystemExit('Source/build work must be under this RetroBoot checkout build/')
    work.mkdir(parents=True, exist_ok=True)

    lock = json.loads(LOCK.read_text())
    q = work / 'qemu'
    c = work / 'classicmac'
    stamp = work / 'prepared.json'

    patches = [(ROOT / e['path'], e['sha256']) for e in lock['patches']]
    identity = ':'.join([sha(LOCK)] + [sha(p) for p, _ in patches])
    if stamp.exists():
        state = json.loads(stamp.read_text())
        if state['identity'] != identity or any(
            not (q / rel).is_file() or sha(q / rel) != digest
            for rel, digest in state['files'].items()
        ):
            raise SystemExit('Prepared G5 sources changed. Choose a fresh build directory; no reset is performed.')
        print(q)
        return

    # Both OS X packages need the native driver that reads detailed
    # timings. The stock driver can drop a 1360 x 768 boot mode to 800 x 600.
    ndrv = lock['firmware']['qemu_vga.ndrv']
    ndrv_src = Path(os.environ.get('PORT_OSX_NDRV_FROM') or
                    ROOT / 'output/canonical-c20/share/qemu/qemu_vga.ndrv')
    if not ndrv_src.is_file():
        raise SystemExit('Build the OS X VGA driver with build_osx_ndrv.py and set PORT_OSX_NDRV_FROM, '
                         'or build the G4 OS X package first.')
    if ndrv_src.stat().st_size != ndrv['bytes'] or sha(ndrv_src) != ndrv['sha256']:
        raise SystemExit(f'OS X qemu_vga.ndrv hash or length mismatch: {ndrv_src}')

    clone(lock['qemu'], q)
    clone(lock['classicmac'], c)
    if subprocess.check_output(['git', '-C', str(q), 'status', '--porcelain'], text=True):
        raise SystemExit('Refusing to patch existing dirty QEMU without matching preparation stamp')

    vgabios = lock['firmware']['vgabios-stdvga.bin']
    vb_path = q / vgabios['source_path']
    if not vb_path.is_file() or sha(vb_path) != vgabios['sha256']:
        raise SystemExit(f'vgabios-stdvga.bin hash mismatch: {vb_path}')

    shutil.copy2(ndrv_src, q / 'pc-bios/qemu_vga.ndrv')

    for path, digest in patches:
        if sha(path) != digest:
            raise SystemExit(f'G5 patch hash mismatch: {path}')
        run('git', '-C', str(q), 'apply', str(path))

    changed = subprocess.check_output(['git', '-C', str(q), 'diff', '--name-only'], text=True).splitlines()
    changed += subprocess.check_output(['git', '-C', str(q), 'ls-files', '--others', '--exclude-standard'], text=True).splitlines()
    changed.append('pc-bios/qemu_vga.ndrv')
    state = {
        'identity': identity,
        'flavor': lock['flavor'],
        'qemu_commit': lock['qemu']['commit'],
        'classicmac_commit': lock['classicmac']['commit'],
        'files': {p: sha(q / p) for p in sorted(set(changed))},
    }
    stamp.write_text(json.dumps(state, indent=2) + '\n')
    print(q)


if __name__ == '__main__':
    main()
