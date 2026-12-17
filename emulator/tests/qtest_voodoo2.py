#!/usr/bin/env python3
"""Exercise Voodoo2 GL ordering, front/back visibility and reset without a guest."""
import argparse
import os
import platform
from pathlib import Path
import re
import socket
from tempfile import TemporaryDirectory
import time

from test_radeon_textures import QMP


def exercise(qemu, support, directory, software):
    endpoint = str(directory / 'qtest')
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(endpoint)
        listener.listen(1)
        listener.settimeout(10)
        qmp = QMP([
            qemu, '-M', 'pc', '-accel', 'tcg', '-L', support, '-S', '-nodefaults',
            '-vga', 'std', '-display', 'none', '-device',
            'voodoo2,addr=03.0,id=v2,gl=on', '-qmp', 'stdio',
            '-qtest', 'unix:' + endpoint, '-qtest-log', os.devnull,
        ], dict(os.environ, RETROBOOT_ALLOW_SW_GL='1' if software else '0'))
        try:
            with listener.accept()[0] as conn, conn.makefile('rwb', buffering=0) as wire:
                conn.settimeout(10)

                def send(command):
                    wire.write((command + '\n').encode())
                    answer = wire.readline().strip()
                    assert answer == b'OK', (command, answer)

                def reg(offset, value):
                    send(f'writel {0xf0000000 + offset:#x} {value:#x}')

                def stats():
                    raw = qmp.cmd('qom-get', path='/machine/peripheral/v2',
                                  property='gl-stats')
                    assert 'gl=on' in raw, raw
                    return {k: int(v) for k, v in re.findall(r'(\w+)=(\d+)', raw)}

                def expect(color, width=320):
                    path = directory / 'frame.ppm'
                    end = time.monotonic() + 3
                    while True:
                        qmp.cmd('screendump', filename=str(path))
                        header, size, scale, pixels = path.read_bytes().split(b'\n', 3)
                        if (header == b'P6' and size == f'{width} 240'.encode() and
                                scale == b'255' and pixels == color * (width * 240)):
                            return
                        assert time.monotonic() < end, (size, pixels[:6], stats())
                        time.sleep(.01)

                def fill(rgb, back):
                    reg(0x110, 0x4200 if back else 0x200)
                    reg(0x148, rgb)
                    reg(0x124, 1)

                # PCI 00:03.0 BAR0, memory enable, video dimensions and mux.
                send('outl 0xcf8 0x80001810')
                send('outl 0xcfc 0xf0000000')
                send('outl 0xcf8 0x80001804')
                send('outw 0xcfc 2')
                reg(0x20c, (240 << 16) | 319)
                reg(0x210, 1)
                fill(0xff0000, False)
                expect(b'\xff\x00\x00')
                before = stats()
                fill(0x0000ff, True)
                # 65 triangles, a state change and one more. The final clear
                # must follow the draws and precede the buffer swap.
                for i, coord in enumerate([1, 1, 80, 1, 1, 80]):
                    reg(8 + i * 4, coord << 4)
                for _ in range(65):
                    reg(0x080, 0)
                reg(0x144, 0x010203)
                reg(0x080, 0)
                fill(0x0000ff, True)
                expect(b'\xff\x00\x00')
                assert stats()['readbacks'] == before['readbacks']
                reg(0x128, 0)
                expect(b'\x00\x00\xff')
                after = stats()
                for k, delta in [('drawn', 66), ('batches', 3), ('readbacks', 1)]:
                    assert after[k] - before[k] == delta, (k, before, after)
                # Keep color1 dynamic while the color combiner becomes
                # constant. Compare every pixel before and after linking.
                def triangle(rgb, repeats):
                    fill(0, True)
                    reg(0x104, 2)  # RGB from color1
                    reg(0x148, rgb)
                    for i in range(repeats):
                        reg(0x144, i)  # split batches without changing the RGB selector
                        reg(0x080, 0)
                    reg(0x128, 0)
                    path = directory / 'frame.ppm'
                    end = time.monotonic() + 3
                    while True:
                        qmp.cmd('screendump', filename=str(path))
                        data = path.read_bytes().split(b'\n', 3)[3]
                        if data[(4 * 320 + 4) * 3: (4 * 320 + 5) * 3] == rgb.to_bytes(3, 'big'):
                            return data
                        assert time.monotonic() < end, (data[:6], stats())
                        time.sleep(.01)

                first = triangle(0x123456, 1)
                assert stats()['variants'] == 0
                triangle(0x654321, 258)
                assert first == triangle(0x123456, 1)
                if platform.machine() == 'x86_64':
                    assert stats()['variants'] == 1, stats()
                changed = triangle(0x654321, 1)
                assert changed == first.replace(bytes.fromhex('123456'), bytes.fromhex('654321'))
                reg(0x104, 0)
                # Consecutive swaps, resize and return to VGA while busy.
                for i in range(16):
                    fill(0x00ff00 if i % 2 else 0xff0000, True)
                    reg(0x128, 0)
                expect(b'\x00\xff\x00')
                reg(0x128, 0)
                reg(0x20c, (240 << 16) | 399)
                fill(0x0000ff, True)
                reg(0x128, 0)
                expect(b'\x00\x00\xff', 400)
                reg(0x128, 0)
                reg(0x210, 0)
                reg(0x20c, (240 << 16) | 319)
                reg(0x210, 1)
                fill(0xff0000, True)
                reg(0x128, 0)
                qmp.cmd('system_reset')
                print('PASS Voodoo2 batching, shader pixels, front and back colors, swaps and resize')
        finally:
            print(qmp.close().strip())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', required=True)
    parser.add_argument('--support', required=True)
    parser.add_argument('--allow-sw-gl', action='store_true')
    args = parser.parse_args()
    with TemporaryDirectory(dir='/tmp') as tmp:
        exercise(args.qemu, args.support, Path(tmp), args.allow_sw_gl)
