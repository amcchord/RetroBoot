"""Read the R100's EDID over its virtual DVI-I DDC bus, without guest media."""
import argparse
import os
import struct
import subprocess


def read_monitor(qemu, support, w, h, enabled):
    card = (f"ati-vga,model=r100,addr=0x11,romfile=,vgamem_mb=32,xres={w},yres={h},"
            "refresh_rate=60000")
    if enabled:
        card += ",x-tiger-monitor=on"
    args = [qemu, "-L", support, "-M", "mac99,via=pmu,usb=off,audiodev=snd0",
            "-audiodev", "none,id=snd0", "-cpu", "7400", "-m", "256",
            "-S", "-nodefaults", "-serial", "none", "-monitor", "none",
            "-nic", "none", "-display", "none", "-qtest", "stdio", "-qtest-log", os.devnull,
            "-vga", "none", "-device", card]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as q:
        def command(line):
            q.stdin.write(line + "\n")
            q.stdin.flush()
            reply = q.stdout.readline().split()
            assert reply and reply[0] == "OK", (line, reply)
            return int(reply[1], 0) if len(reply) > 1 else None

        def word(address, value):
            command(f"write {address:#x} 4 0x{struct.pack('<I', value).hex()}")

        def pins(mask):
            # GPIO_DVI_DDC output enables. Bits 1 and 0 pull SCL and SDA low.
            command(f"writeb 0x88000066 {mask}")

        def bit(out):
            data = 0 if out else 1
            pins(2 | data)
            pins(data)
            sample = command("readb 0x88000065") & 1
            pins(2 | data)
            return sample

        def start(byte):
            pins(0)
            pins(1)
            pins(3)
            send(byte)

        def send(byte):
            for shift in reversed(range(8)):
                bit(byte & (1 << shift))
            assert bit(1) == 0, f"No DDC ACK for {byte:#x}"

        try:
            for reg, value in ((0x18, 0x88000000), (4, 2)):
                word(0xf2800000, 0x80000000 | (0x11 << 11) | reg)
                word(0xf2c00000, value)
            start(0xa0)
            send(0)
            start(0xa1)
            edid = bytearray()
            for i in range(128):
                edid.append(sum(bit(1) << n for n in reversed(range(8))))
                bit(i == 127)
            pins(3)
            pins(1)
            pins(0)
            return edid
        finally:
            q.terminate()
            q.wait(timeout=5)


def check(qemu, support, w, h, enabled=True):
    edid = read_monitor(qemu, support, w, h, enabled)
    assert edid[:8] == bytes.fromhex("00ffffffffffff00") and sum(edid) % 256 == 0
    d = edid[54:72]
    assert d[2] + ((d[4] >> 4) << 8) == w
    assert d[5] + ((d[7] >> 4) << 8) == h
    if not enabled:
        assert edid[19] == 4 and edid[20] & 0x80
        return
    assert edid[19:21] == bytes([3, 8]) and edid[126] == 0
    assert edid[24] == 0x0e  # analog RGB with a preferred timing
    assert edid[12:16] == struct.pack("<HH", w, h)
    assert d[12] + ((d[14] >> 4) << 8) == w * 254 // 720
    assert d[13] + ((d[14] & 15) << 8) == h * 254 // 720
    clock = int.from_bytes(d[:2], "little") * 10000
    assert clock <= 165000000
    assert abs(clock / ((w + d[3]) * (h + d[6])) - 60) < .05


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--qemu", required=True)
    parser.add_argument("--support", required=True)
    args = parser.parse_args()
    check(args.qemu, args.support, 1280, 800, False)
    for size in ((640, 480), (1024, 768), (1360, 768), (1920, 1080), (1920, 1200)):
        check(args.qemu, args.support, *size)
