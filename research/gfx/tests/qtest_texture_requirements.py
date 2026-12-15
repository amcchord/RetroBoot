#!/usr/bin/env python3
"""Actual renderer realization controls for optional R100 sampling.

Mesa's diagnostic extension mask simulates a host without border sampling.
No Apple software is used; this never changes the product environment.
"""
import argparse
import os
import subprocess


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--qemu', required=True)
    ap.add_argument('--support', required=True)
    a = ap.parse_args()
    base = [a.qemu, '-M', 'mac99,audiodev=snd0', '-audiodev', 'none,id=snd0',
            '-L', a.support, '-S', '-nodefaults', '-display', 'none',
            '-vga', 'none', '-serial', 'none', '-monitor', 'none']
    cases = [
        ('disabled retains host without border clamp', False, True, False, True),
        ('enabled refuses missing border clamp', True, True, False, False),
        ('enabled refuses explicitly disabled 3D', True, False, True, False),
    ]
    for name, feature, mask, off, starts in cases:
        env = dict(os.environ)
        if mask:
            env['MESA_EXTENSION_OVERRIDE'] = (
                '-GL_EXT_texture_border_clamp -GL_OES_texture_border_clamp')
        else:
            env.pop('MESA_EXTENSION_OVERRIDE', None)
        if off:
            env['RETROBOOT_ATI_3D'] = 'off'
        else:
            env.pop('RETROBOOT_ATI_3D', None)
        p = subprocess.Popen(base + ['-device',
            'ati-vga,model=r100,romfile=,x-texture-sampling=' +
            ('on' if feature else 'off')], env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            _, err = p.communicate(timeout=2)
            assert not starts and p.returncode != 0, (name, p.returncode, err)
            assert ('requires ES border clamp' if mask else
                    'conflicts with disabled 3D') in err, (name, err)
        except subprocess.TimeoutExpired:
            p.terminate()
            _, err = p.communicate(timeout=5)
            assert starts and '3D engine on host GL:' in err, (name, err)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        print('PASS', name)


if __name__ == '__main__':
    main()
