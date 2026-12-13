#!/usr/bin/env python3
"""Generate manifest.json for the Power Mac G5 (linux-ppc64-g5) package."""
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

root = Path(__file__).resolve().parents[2]
package, work = map(Path, sys.argv[1:3])
lock = json.loads((root / 'emulator/manifests/g5.lock.json').read_text())

files = [
    'bin/qemu-system-ppc64',
    'bin/qemu-img',
    'share/qemu/openbios-ppc64-g5',
    'share/qemu/qemu_vga.ndrv',
    'share/qemu/vgabios-stdvga.bin',
]

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

manifest = {
    'schema_version': 1,
    'flavor': lock['flavor'],
    'package': lock['package'],
    'package_revision': lock['package_revision'],
    'host': {
        'system': platform.system(),
        'machine': platform.machine(),
        'platform': platform.platform(),
    },
    'sources': lock,
    'prepared': json.loads((work / 'prepared.json').read_text()),
    'files': {
        rel: {
            'sha256': sha(package / rel),
            'bytes': (package / rel).stat().st_size,
        }
        for rel in files
    },
    'compiler': subprocess.check_output(['cc', '--version'], text=True).splitlines()[0],
    'build': {
        'extra_cflags': os.environ.get('PORT_OPT_CFLAGS', '-O2'),
        'display_backend': 'retroboot',
        'stripped': True,
        'openbios': os.environ.get('PORT_G5_FIRMWARE', 'pinned'),
        'package_revision': lock['package_revision'],
        'profile': 'powermac-g5',
    },
    'features': list(lock['features']),
    'dependencies': subprocess.check_output(
        ['pkg-config', '--modversion', 'glib-2.0', 'pixman-1', 'slirp', 'alsa'],
        text=True,
    ).splitlines(),
    'port_source_files': {
        str(f.relative_to(root)): sha(f)
        for f in sorted((root / 'emulator').rglob('*'))
        if f.is_file() and '__pycache__' not in str(f)
    },
    'runtime_qualification': 'not run',
}

(package / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
print(json.dumps({'package': str(package), 'features': manifest['features'],
                  'qemu_bytes': manifest['files']['bin/qemu-system-ppc64']['bytes']}, indent=2))
