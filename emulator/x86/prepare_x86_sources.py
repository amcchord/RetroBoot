#!/usr/bin/env python3
"""Prepare and verify the RetroBoot x86 (QEMU 11.0.2) source tree."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / 'emulator/manifests/x86.lock.json'


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(*cmd: str) -> None:
    subprocess.run(list(cmd), check=True)


def clone(spec: dict, dest: Path) -> None:
    if not dest.exists():
        args = ['git', 'clone', '--depth', '1']
        if 'tag' in spec:
            args += ['--branch', spec['tag']]
        args += [spec['url'], str(dest)]
        run(*args)
    head = subprocess.check_output(['git', '-C', str(dest), 'rev-parse', 'HEAD'], text=True).strip()
    if head != spec['commit']:
        if subprocess.check_output(['git', '-C', str(dest), 'status', '--porcelain'], text=True):
            raise SystemExit(f'Refusing to modify dirty dependency: {dest}')
        run('git', '-C', str(dest), 'fetch', '--depth', '1', 'origin', spec['commit'])
        run('git', '-C', str(dest), 'checkout', '--detach', spec['commit'])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--work-dir', type=Path, default=ROOT / 'build/linux-x86')
    args = ap.parse_args()
    work = args.work_dir.resolve()
    if not work.is_relative_to(ROOT / 'build'):
        raise SystemExit('Source/build work must be under this RetroBoot checkout build/')
    work.mkdir(parents=True, exist_ok=True)

    lock = json.loads(LOCK.read_text())
    q = work / 'qemu'
    c = work / 'classicmac'
    stamp = work / 'prepared.json'

    rb_patches = [(ROOT / e['path'], e['sha256']) for e in lock['retroboot_patches']]
    identity = ':'.join([sha(LOCK)] + [sha(p) for p, _ in rb_patches])
    if stamp.exists():
        state = json.loads(stamp.read_text())
        if state['identity'] != identity or any(
            not (q / p).is_file() or sha(q / p) != v for p, v in state['files'].items()
        ):
            raise SystemExit('Prepared x86 sources changed. Choose a fresh build directory.')
        print(q)
        return

    clone(lock['classicmac'], c)
    clone(lock['qemu'], q)
    if subprocess.check_output(['git', '-C', str(q), 'status', '--porcelain'], text=True):
        raise SystemExit('Refusing to patch dirty QEMU without matching preparation stamp')

    for entry in lock['classicmac_patches']:
        patch = c / entry['path']
        if sha(patch) != entry['sha256']:
            raise SystemExit(f'ClassicMac patch hash mismatch: {patch}')
        run('git', '-C', str(q), 'apply', str(patch))

    for path, digest in rb_patches:
        if sha(path) != digest:
            raise SystemExit(f'RetroBoot x86 patch hash mismatch: {path}')
        run('git', '-C', str(q), 'apply', str(path))

    changed = subprocess.check_output(['git', '-C', str(q), 'diff', '--name-only'], text=True).splitlines()
    changed += subprocess.check_output(
        ['git', '-C', str(q), 'ls-files', '--others', '--exclude-standard'], text=True
    ).splitlines()
    state = {
        'identity': identity,
        'flavor': lock['flavor'],
        'lock': str(LOCK.relative_to(ROOT)),
        'classicmac_commit': lock['classicmac']['commit'],
        'qemu_commit': lock['qemu']['commit'],
        'files': {p: sha(q / p) for p in sorted(set(changed))},
    }
    stamp.write_text(json.dumps(state, indent=2) + '\n')
    print(q)


if __name__ == '__main__':
    main()
