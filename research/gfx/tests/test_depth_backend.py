#!/usr/bin/env python3
"""ASan controls for actual GLR depth completion and command dispatch.

No GPU or guest starts. QEMU threading/events are real; BQL, VM-stop delivery
and reset/error GL calls are explicitly simulated. Native controls stay separate.
"""
import argparse
import hashlib
from pathlib import Path
import shlex
import subprocess

APPROVED_SOURCE = {
    'f47ce6696e25855ca4c574da0c8561837032014114c22510e743afd2ab21abbc',
    'e3c9dcd27d7937d4b09f23fb422b3e8b7c85e1e29046d246dc013a451cc6c599',
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    options = parser.parse_args()
    source, build, work = (p.resolve() for p in (options.source, options.build, options.work))
    renderer = source / 'hw/display/ati_glr.c'
    digest = hashlib.sha256(renderer.read_bytes()).hexdigest()
    if digest not in APPROVED_SOURCE:
        parser.error('Renderer source differs from the reviewed backend')
    work.mkdir(parents=True, exist_ok=False)
    subprocess.run(['ninja', '-C', str(build), '-j', '4', 'libqom.a'], check=True)
    flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', 'glib-2.0', 'pixman-1'], text=True))
    libs = shlex.split(subprocess.check_output(['pkg-config', '--libs', 'glib-2.0', 'gio-2.0', 'pixman-1'], text=True))
    executable = work / 'test-depth-backend'
    command = ['cc', '-O1', '-g', '-Wall', '-Werror', '-fsanitize=address',
               '-ffunction-sections', '-fdata-sections', '-I'+str(build),
               '-I'+str(source/'include'), '-I'+str(source),
               '-DATI_GLR_SOURCE="'+str(renderer)+'"', *flags,
               str(Path(__file__).with_suffix('.c')),
               str(build/'libcommon.a.p/hw_display_ati_gl.c.o'),
               '-Wl,--start-group', str(build/'libqemuutil.a'), str(build/'libqom.a'),
               '-Wl,--end-group', *libs, '-Wl,--gc-sections',
               '-Wl,--wrap=qemu_event_set', '-Wl,--wrap=qemu_event_wait',
               '-Wl,--wrap=qemu_event_destroy', '-pthread', '-lm', '-ldl', '-o', str(executable)]
    compiled = subprocess.run(command, capture_output=True, text=True)
    (work/'compile.log').write_text(compiled.stdout+compiled.stderr)
    compiled.check_returncode()
    result = subprocess.run([str(executable)], timeout=20, capture_output=True, text=True)
    (work/'result.log').write_text(result.stdout+result.stderr)
    print(result.stdout, end='')
    result.check_returncode()


if __name__ == '__main__':
    main()
