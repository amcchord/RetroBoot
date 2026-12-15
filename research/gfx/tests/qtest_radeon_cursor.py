#!/usr/bin/env python3
"""Check Radeon monochrome/ARGB cursor pixels and edges without guest software."""
import argparse
import json
from pathlib import Path
import socket
import struct
import tempfile
from qtest_r100 import QTest, cfg_w, reg_w


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", required=True)
    parser.add_argument("--support", required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="rb-argb-cursor-") as temp:
        root = Path(temp)
        qmp = root / "qmp.sock"
        q = QTest(args.qemu, ["-L", args.support, "-qmp",
                              f"unix:{qmp},server=on,wait=off"],
                  dev_extra=",guest_hwcursor=on")
        try:
            sock = socket.socket(socket.AF_UNIX)
            sock.settimeout(10)
            sock.connect(str(qmp))
            stream = sock.makefile("rw")
            stream.readline()

            def command(name, **arguments):
                stream.write(json.dumps({"execute": name, "arguments": arguments}) + "\n")
                stream.flush()
                while True:
                    answer = json.loads(stream.readline())
                    if "error" in answer:
                        raise RuntimeError(answer)
                    if "return" in answer:
                        return answer["return"]

            command("qmp_capabilities")
            cfg_w(q, 0x10, 0x84000000)
            cfg_w(q, 0x18, 0x88000000)
            cfg_w(q, 0x04, 7)
            q.write(0x84010000, bytes.fromhex("ff0000ff") * (64 * 64))
            cursor = bytearray(64 * 64 * 4)
            cursor[:8] = bytes.fromhex("80ff0000ff00ff00")
            q.write(0x84040000, cursor)
            for register, value in {
                0x148: 0x01ff0000, 0xe0: 2,
                0x200: (7 << 16) | 39, 0x208: (63 << 16) | 108,
                0x224: 0x10000, 0x228: 0, 0x22c: 8,
                0x260: 0x40000, 0x264: (5 << 16) | 5, 0x268: 0,
                0x54: 0x8000,
            }.items():
                reg_w(q, register, value)

            def screenshot(name):
                path = root / name
                command("screendump", filename=str(path))
                magic, geometry, maximum, pixels = path.read_bytes().split(b"\n", 3)
                assert magic == b"P6" and maximum == b"255"
                w, h = map(int, geometry.split())
                assert (w, h) == (64, 64), (w, h)
                return lambda x, y: pixels[(y * w + x) * 3:(y * w + x) * 3 + 3]

            # Mac OS 9 advances CUR_OFFSET by 16 bytes per clipped top row.
            # Horizontal clipping is in pixels within the two 64-bit planes;
            # it must never subtract bytes from the cursor's VRAM address.
            mono = bytearray()
            for y in range(64):
                a = x = 0
                for col in range(64):
                    code = (col + 3 * y) % 4
                    a = (a << 1) | (code >> 1)
                    x = (x << 1) | (code & 1)
                mono += struct.pack(">QQ", a, x)
            q.write(0x84040000, mono)
            reg_w(q, 0xe0, 0)
            cases = 0
            for depth, packed, background in (
                    (6, bytes.fromhex("ff000000"), bytes((0, 0, 255))),
                    (4, bytes.fromhex("1f00"), bytes((0, 0, 248)))):
                reg_w(q, 0x50, 0x03000000 | (depth << 8) | 0x10000)
                q.write(0x84010000, packed * (64 * 64))
                reg_w(q, 0x26c, 0)
                reg_w(q, 0x270, 0xffffff)
                for yorigin in (0, 1, 63):
                    for xorigin in (0, 1, 7, 8, 31, 63):
                        for xpos, ypos in ((0, 0), (5, 5), (63, 63), (64, 5)):
                            reg_w(q, 0x260, 0x40000 + yorigin * 16)
                            reg_w(q, 0x268, (xorigin << 16) | yorigin)
                            reg_w(q, 0x264, (xpos << 16) | ypos)
                            pixel = screenshot("mono.ppm")
                            for sy in range(64):
                                for sx in range(64):
                                    want = background
                                    dx, dy = sx - xpos, sy - ypos
                                    if 0 <= dx < 64 - xorigin and 0 <= dy < 64 - yorigin:
                                        code = (dx + xorigin + 3 * (dy + yorigin)) % 4
                                        if code == 0:
                                            want = bytes((0, 0, 0))
                                        elif code == 1:
                                            want = bytes((255, 255, 255))
                                        elif code == 3:
                                            want = bytes(c ^ 255 for c in background)
                                    assert pixel(sx, sy) == want, (
                                        "mono", depth, xorigin, yorigin, xpos, ypos,
                                        sx, sy, pixel(sx, sy), want)
                            cases += 1
                # Disabling the cursor must erase every formerly drawn pixel.
                reg_w(q, 0x50, 0x03000000 | (depth << 8))
                pixel = screenshot("disabled.ppm")
                # With no cursor, 16-bit scanout uses pixman's shared surface
                # (full-range RGB), rather than VGA's shadow conversion.
                assert all(pixel(x, y) == bytes((0, 0, 255))
                           for y in range(64) for x in range(64))
            print(f"PASS {cases} monochrome edge/plane/depth cases and disable erasure")

            q.write(0x84010000, bytes.fromhex("ff0000ff") * (64 * 64))
            q.write(0x84040000, cursor)
            reg_w(q, 0xe0, 2)
            reg_w(q, 0x260, 0x40000)
            reg_w(q, 0x264, (5 << 16) | 5)
            for mode in (2, 3):
                reg_w(q, 0x268, 0)
                reg_w(q, 0x50, 0x03000000 | (6 << 8) | (mode << 20) | 0x10000)
                pixel = screenshot(f"mode{mode}.ppm")
                assert pixel(0, 0) == bytes((0, 0, 255))
                assert pixel(5, 5) == bytes((128, 0, 127)), pixel(5, 5)
                assert pixel(6, 5) == bytes((0, 255, 0)), pixel(6, 5)
                assert pixel(7, 5) == bytes((0, 0, 255)), pixel(7, 5)
                reg_w(q, 0x268, 1 << 16)
                pixel = screenshot(f"mode{mode}-clip.ppm")
                assert pixel(5, 5) == bytes((0, 255, 0)), pixel(5, 5)
                print(f"PASS mode {mode}: transparent/opaque/alpha cursor and left clipping")
            reg_w(q, 0x264, (63 << 16) | 5)
            reg_w(q, 0x268, 0)
            pixel = screenshot("right-edge.ppm")
            assert pixel(63, 5) == bytes((128, 0, 127))
            assert pixel(0, 6) == bytes((0, 0, 255))
            print("PASS right-edge clipping does not wrap onto the next row")
            print("RESULT ok")
            stream.close()
            sock.close()
        finally:
            print(q.close()[-1000:])


if __name__ == "__main__":
    main()
