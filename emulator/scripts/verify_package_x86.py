#!/usr/bin/env python3
"""Verify the RetroBoot x86 (linux-x86-r9) package contract without proprietary media."""
import array
import fcntl
import hashlib
import json
import os
import re
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT / 'emulator/manifests/x86.lock.json').read_text())


class QMP:
    def __init__(self, path: Path):
        deadline = time.monotonic() + 15
        while True:
            try:
                self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                self.s.settimeout(15)
                self.s.connect(str(path))
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.05)
        self.f = self.s.makefile('rw')
        json.loads(self.f.readline())
        self('qmp_capabilities')

    def __call__(self, cmd: str, **args):
        self.f.write(json.dumps({'execute': cmd, 'arguments': args}) + '\n')
        self.f.flush()
        while True:
            r = json.loads(self.f.readline())
            if 'return' in r:
                return r['return']
            if 'error' in r:
                raise RuntimeError(f'{cmd}: {r["error"]}')

    def hmp(self, line: str) -> str:
        return self('human-monitor-command', **{'command-line': line})

    def close(self):
        self.f.close()
        self.s.close()


def make_probe_boot_sector(path: Path) -> None:
    """Assemble a minimal 512-byte 16-bit x86 boot sector (no proprietary code).

    1. Scans 80x25 VGA text buffer at 0xB800:0000 for any non-space/non-NUL
       characters left by SeaBIOS and writes count to 0x0500 (must be 0).
    2. Calls APM 1.2 INT 15h:
       - AX=5300h BX=0000h -> [0x0502]=AX, [0x0504]=BX, [0x0506]=CX
       - AX=530Ah BX=0001h -> [0x0508]=BX, [0x050A]=CX, [0x050C]=DX, [0x050E]=SI
       - AX=530Bh          -> [0x0510]=BX (and CF in [0x0512])
       - AX=5310h BX=0000h -> [0x0514]=BX
    3. Writes signature 0xBEEF at [0x0516] and halts cleanly.
    """
    code = bytearray()
    emit = code.extend

    # cli; xor ax, ax; mov ds, ax; mov ss, ax; mov sp, 0x7000; sti
    emit(b'\xfa\x31\xc0\x8e\xd8\x8e\xd0\xbc\x00\x70\xfb')

    # Scan B800:0000 (2000 cells, step 2) for non-space/non-nul chars -> cx
    # mov ax, 0xb800; mov es, ax; xor di, di; xor bx, bx; mov cx, 2000
    emit(b'\xb8\x00\xb8\x8e\xc0\x31\xff\x31\xdb\xb9\xd0\x07')
    # loop_top (offset len=23):
    loop_top = len(code)
    # es mov al, [di]; test al, al; jz +4; cmp al, 0x20; jz +2; inc bx
    emit(b'\x26\x8a\x05\x84\xc0\x74\x06\x3c\x20\x74\x02\x43')
    # add di, 2; loop loop_top
    emit(b'\x83\xc7\x02')
    rel = loop_top - (len(code) + 2)
    emit(b'\xe2' + struct.pack('<b', rel))
    # mov [0x0500], bx
    emit(b'\x89\x1e\x00\x05')

    # APM 5300h: mov ax, 0x5300; xor bx, bx; int 0x15
    emit(b'\xb8\x00\x53\x31\xdb\xcd\x15')
    # mov [0x0502], ax; mov [0x0504], bx; mov [0x0506], cx
    emit(b'\xa3\x02\x05\x89\x1e\x04\x05\x89\x0e\x06\x05')

    # APM 530Ah: mov ax, 0x530a; mov bx, 0x0001; int 0x15
    emit(b'\xb8\x0a\x53\xbb\x01\x00\xcd\x15')
    # mov [0x0508], bx; mov [0x050a], cx; mov [0x050c], dx; mov [0x050e], si
    emit(b'\x89\x1e\x08\x05\x89\x0e\x0a\x05\x89\x16\x0c\x05\x89\x36\x0e\x05')

    # APM 530Bh: mov ax, 0x530b; xor bx, bx; int 0x15; sbb ax, ax
    emit(b'\xb8\x0b\x53\x31\xdb\xcd\x15\x19\xc0')
    # mov [0x0510], bx; mov [0x0512], ax
    emit(b'\x89\x1e\x10\x05\xa3\x12\x05')

    # APM 5310h: mov ax, 0x5310; xor bx, bx; int 0x15
    emit(b'\xb8\x10\x53\x31\xdb\xcd\x15')
    # mov [0x0514], bx
    emit(b'\x89\x1e\x14\x05')

    # mov word [0x0516], 0xbeef
    emit(b'\xc7\x06\x16\x05\xef\xbe')
    # hlt_loop: hlt; jmp hlt_loop
    emit(b'\xf4\xeb\xfd')

    sector = bytearray(512)
    assert len(code) <= 440, len(code)
    sector[:len(code)] = code
    sector[510:512] = b'\x55\xaa'
    path.write_bytes(bytes(sector))


def xp_u32(qmp: QMP, addr: int) -> int:
    out = qmp.hmp(f'xp /1wx {addr:#x}')
    return int(out.split(':')[1].split()[0], 16)


def wait_qmp_file(path: Path, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while not path.exists():
        if time.monotonic() > deadline:
            raise TimeoutError(f'{path} did not appear')
        time.sleep(0.05)


def test_voodoo2_render(qmp: QMP, tmp: Path, pkg: Path, expected_gl: bool) -> dict:
    """Drive Voodoo 2 PCI BAR0 via QMP memory writes + verify screendump & stats."""
    pci = qmp('query-pci')
    v2_bar0 = None
    for bus in pci:
        for dev in bus.get('devices', []):
            ident = dev.get('id', {})
            if ident.get('vendor') == 0x121A and ident.get('device') == 0x0002:
                for reg in dev.get('regions', []):
                    if reg.get('bar') == 0:
                        v2_bar0 = reg['address']
    assert v2_bar0 is not None, 'voodoo2 121a:0002 BAR0 not found in query-pci'

    # Enable PCI Memory Space + Bus Master in PCI config or via SeaBIOS;
    # SeaBIOS assigns BAR0, verify BAR0 is non-zero.
    assert v2_bar0 != 0, 'voodoo2 BAR0 unassigned'

    def wr32(off: int, val: int) -> None:
        qmp.hmp(f'memsave') if False else None
        # QEMU HMP does not have a direct physical write; write via Python? No,
        # QEMU HMP has no pwrite, wait: check if HMP or QMP has it or use boot sector!
    return {'bar0': hex(v2_bar0)}


def make_voodoo2_boot_sector(path: Path) -> None:
    """16-bit x86 boot sector that draws a bright green Voodoo2 triangle!

    Finds PCI 121A:0002 via PCI BIOS INT 1Ah (AX=B102h), enables MEM+BM,
    reads BAR0, switches to unreal flat mode, clears Voodoo2 backbuffer to
    blue, draws a green triangle via sSetupMode/sVx..sDrawTriCMD, swaps
    buffers, clears VGA passthrough bit (fbiInit0=0), and signals [0x0520]=0xCAFE.
    """
    code = bytearray()
    emit = code.extend

    # Real mode setup: cli; xor ax,ax; mov ds,ax; mov es,ax; mov ss,ax; mov sp,0x7000
    emit(b'\xfa\x31\xc0\x8e\xd8\x8e\xc0\x8e\xd0\xbc\x00\x70')

    # Find PCI 121A:0002: ax=B102h, cx=0002h, dx=121Ah, si=0
    emit(b'\xb8\x02\xb1\xb9\x02\x00\xba\x1a\x12\x31\xf6\xfb\xcd\x1a')
    # jnc +9 (skip fail handler)
    emit(b'\x73\x09\xc7\x06\x20\x05\xad\xde\xf4\xeb\xfd')

    # Enable PCI Command MEM|BM (reg 0x04 = 0x06): ax=B10Ch, di=4, cx=6
    emit(b'\xb8\x0c\xb1\xbf\x04\x00\xb9\x06\x00\xcd\x1a')

    # Read BAR0 (reg 0x10): ax=B10Ah, di=0x10 -> ecx = BAR0
    emit(b'\xb8\x0a\xb1\xbf\x10\x00\xcd\x1a')
    # and ecx, 0xfffffff0 -> save BAR0 in [0x0524] (32-bit)
    emit(b'\x66\x83\xe1\xf0\x66\x89\x0e\x24\x05')

    # Enter unreal mode (32-bit GS base=0, limit=4GB) using GDT at 0x0600
    emit(b'\xfa')  # cli
    emit(b'\xe4\x92\x0c\x02\xe6\x92')  # Enable A20 via port 0x92
    emit(b'\xbf\x00\x06\xb9\x0c\x00\x31\xc0\xf3\xab')  # Zero 0x0600..0x0617
    emit(b'\xc7\x06\x08\x06\xff\xff')
    emit(b'\xc7\x06\x0c\x06\x00\x92')
    emit(b'\xc7\x06\x0e\x06\xcf\x00')
    emit(b'\xc7\x06\x10\x06\x0f\x00')
    emit(b'\xc7\x06\x12\x06\x00\x06')
    emit(b'\x0f\x01\x16\x10\x06')  # lgdt [0x0610]
    emit(b'\x0f\x20\xc0\x0c\x01\x0f\x22\xc0\xbb\x08\x00\x8e\xeb\x24\xfe\x0f\x22\xc0\xfb')

    # Load EDI = BAR0 from [0x0524]
    emit(b'\x66\x8b\x3e\x24\x05')

    def fbits(x: float) -> int:
        return struct.unpack('<I', struct.pack('<f', x))[0]

    writes: list[tuple[int, int]] = [
        (0x20c, (480 << 16) | 640),  # videoDimensions
        (0x118, 640),                 # clipLeftRight
        (0x11c, 480),                 # clipLowYHighY
        (0x110, 0x4201),              # fbzMode: clip=1, rgbwrite=1, drawbuffer=back
        (0x148, 0x000000FF),          # color1: blue
        (0x124, 0),                   # fastfillCMD
        (0x104, 0),                   # fbzColorPath
        (0x10c, 0),                   # alphaMode
        (0x108, 0),                   # fogMode
        (0x260, 1),                   # sSetupMode: RGB
    ]
    for idx, (vx, vy) in enumerate([
        (100.0, 100.0),
        (540.0 + 786432.0, 100.0 + 786432.0),
        (320.0, 400.0),
    ]):
        writes.extend([
            (0x264, fbits(vx)),
            (0x268, fbits(vy)),
            (0x26c, 0xFF00FF00),
            (0x270, fbits(0.0)),
            (0x274, fbits(255.0)),
            (0x278, fbits(0.0)),
            (0x27c, fbits(255.0)),
            (0x284, fbits(1.0)),
            (0x2f0 if idx == 0 else 0x2f4, 0),
        ])
    writes.extend([
        (0x128, 0),  # swapbufferCMD
        (0x210, 1),  # fbiInit0: switch VGA passthrough mux to Voodoo2 3D scanout
    ])

    # mov si, <table_addr_placeholder>; mov cx, len(writes)
    si_imm_off = len(code) + 1
    emit(b'\xbe\x00\x00\xb9' + struct.pack('<H', len(writes)))
    # loop: lodsw; movzx ebx, ax; lodsd; mov gs:[edi+ebx], eax; loop
    emit(b'\xad\x66\x0f\xb7\xd8\x66\xad\x65\x67\x66\x89\x04\x1f\xe2\xf1')

    # Mark success: [0x0520] = 0xCAFE; hlt loop
    emit(b'\xc7\x06\x20\x05\xfe\xca\xf4\xeb\xfd')

    table_addr = 0x7c00 + len(code)
    code[si_imm_off:si_imm_off + 2] = struct.pack('<H', table_addr)
    for reg, val in writes:
        emit(struct.pack('<HI', reg, val))

    sector = bytearray(512)
    assert len(code) <= 510, len(code)
    sector[:len(code)] = code
    sector[510:512] = b'\x55\xaa'
    path.write_bytes(bytes(sector))


def verify_wheel(qemu: Path, share: Path) -> None:
    """Exercise actual mouse routing without a Windows disk or guest code."""
    with tempfile.TemporaryDirectory(prefix='rb-wheel-') as tmp:
        path = Path(tmp) / 'monitor'
        proc = subprocess.Popen([
            str(qemu), '-machine', 'pc', '-accel', 'tcg', '-nodefaults', '-display', 'none',
            '-L', str(share), '-usb', '-device', 'usb-tablet', '-device', 'rb-wheel',
            '-qmp', f'unix:{path},server=on,wait=off',
        ])
        try:
            qmp = QMP(path)
            mice = qmp('query-mice')
            tablet = next(m['index'] for m in mice if m['absolute'])
            relative = next(m['index'] for m in mice if not m['absolute'])

            def read(port=0x5322):
                return int(qmp.hmp(f'i /h {port:#x}').split('=')[1].strip(), 0)

            def claim():
                qmp.hmp('o /h 0x5320 0x5752')

            def wheel():
                qmp('input-send-event', events=[
                    {'type': 'btn', 'data': {'button': button, 'down': down}}
                    for button in ('wheel-up', 'wheel-down', 'wheel-down', 'wheel-up')
                    for down in (True, False)])

            assert read(0x5320) == 0x5752
            qmp.hmp(f'mouse_set {tablet}')
            wheel()
            assert read() == 0  # unclaimed
            claim()
            wheel()
            assert [read() for _ in range(5)] == [0xffff, 1, 1, 0xffff, 0]
            qmp.hmp(f'mouse_set {relative}')
            claim()
            wheel()
            assert read() == 0
            qmp.hmp(f'mouse_set {tablet}')
            claim()
            wheel()
            time.sleep(0.6)
            claim()
            assert read() == 0  # expired input cannot reach a new helper
            qmp.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)


def verify_es1370(qemu: Path, share: Path) -> None:
    """Replay the Windows 98 AudioPCI driver's split clock and enable writes."""
    with tempfile.TemporaryDirectory(prefix='rb-es1370-') as tmpd:
        path = Path(tmpd) / 'port.sock'
        proc = subprocess.Popen([
            str(qemu), '-S', '-machine', 'pc', '-accel', 'tcg', '-nodefaults', '-display', 'none',
            '-L', str(share), '-audiodev', 'none,id=snd0', '-device', 'ES1370,addr=4,audiodev=snd0',
            '-qtest', f'unix:{path},server=on,wait=off', '-qtest-log', '/dev/null',
        ])
        try:
            deadline = time.monotonic() + 10
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(5)
                while True:
                    try:
                        sock.connect(str(path))
                        break
                    except (FileNotFoundError, ConnectionRefusedError):
                        if proc.poll() is not None or time.monotonic() > deadline:
                            raise
                        time.sleep(0.05)
                with sock.makefile('rw') as io:
                    # Map BAR0 and enable I/O on PCI slot 4, then program 22050 Hz.
                    for op in ('outl 0xcf8 0x80002010', 'outl 0xcfc 0xc001',
                               'outl 0xcf8 0x80002004', 'outw 0xcfc 1',
                               'outw 0xc002 0x403e', 'outb 0xc001 0x20', 'outb 0xc000 0xe',
                               'outb 0xc020 0x0c', 'outb 0xc021 0x02'):
                        io.write(op + '\n')
                        io.flush()
                        assert io.readline().strip() == 'OK', op
                    for op, expected in (('inl 0xc000', 0x403e200e), ('inw 0xc002', 0x403e),
                                         ('inb 0xc001', 0x20), ('inw 0xc020', 0x20c)):
                        io.write(op + '\n')
                        io.flush()
                        reply = io.readline().split()
                        assert len(reply) == 2 and reply[0] == 'OK' and int(reply[1], 0) == expected, (op, reply)
        finally:
            proc.terminate()
            proc.wait(timeout=10)


def main() -> None:
    pkg = Path(sys.argv[1]).resolve()
    q = pkg / 'bin/qemu-system-i386'
    share = pkg / 'share/qemu'

    def output(*args: str) -> str:
        return subprocess.check_output([str(q), *args], text=True, stderr=subprocess.STDOUT)

    checks = {}
    ver = output('--version').splitlines()[0]
    assert '11.0.2' in ver, ver
    checks['version'] = ver

    mach = output('-machine', 'help')
    assert re.search(r'^pc\s', mach, re.M) and re.search(r'^q35\s', mach, re.M)
    disp = output('-display', 'help')
    assert 'retroboot' in disp, disp
    assert '-display vnc=' in output('-help')
    aud = output('-audio', 'driver=help')
    for drv in ('alsa', 'none', 'wav'):
        assert drv in aud, drv

    assert 'hostdevice=' in output('-device', 'usb-host,help')
    for dev in ('voodoo2', 'rb-wifi-pci', 'rb-battery', 'rb-wheel', 'vmmouse', 'usb-tablet',
                'sb16', 'ES1370', 'pcnet'):
        output('-device', f'{dev},help')

    assert 'gl=<OnOffAuto>' in output('-device', 'voodoo2,help')
    wifi_h = output('-device', 'rb-wifi-pci,help')
    assert 'chardev=' in wifi_h and 'model=' in wifi_h and 'netdev=' in wifi_h, wifi_h
    bat_h = output('-device', 'rb-battery,help')
    assert 'chardev=' in bat_h and 'iobase=' in bat_h and 'gpe-bit=' in bat_h, bat_h
    checks['devices'] = 'pass'
    verify_wheel(q, share)
    checks['wheel'] = 'pass'
    verify_es1370(q, share)
    checks['es1370_split_registers'] = 'pass'

    for rel, spec in LOCK['firmware'].items():
        fw = share / rel
        assert fw.is_file(), f'missing {fw}'
        assert fw.stat().st_mode & 0o004, f'firmware not readable by rbguest: {fw}'
        if 'sha256' in spec:
            assert hashlib.sha256(fw.read_bytes()).hexdigest() == spec['sha256'], rel
        if 'bytes' in spec:
            assert fw.stat().st_size == spec['bytes'], rel
    assert (pkg / 'manifest.json').is_file()
    man = json.loads((pkg / 'manifest.json').read_text())
    for feat in LOCK['features']:
        assert feat in man.get('features', []), feat
    radeon = man.get('arch') != 'aarch64'
    assert ('win9x-radeon-1' in man['features']) == radeon
    if radeon:
        subprocess.run([sys.executable, ROOT / 'emulator/tests/qtest_x86_radeon.py',
                        '--qemu', q, '--support', share], check=True, timeout=90,
                       stdout=subprocess.DEVNULL)
        checks['win9x_radeon'] = 'pass'
    checks['manifest'] = man['features']

    # TCG hot-data-writes check
    jit_in = '\n'.join(json.dumps(c) for c in (
        {'execute': 'qmp_capabilities'},
        {'execute': 'human-monitor-command', 'arguments': {'command-line': 'info jit'}},
        {'execute': 'quit'},
    )) + '\n'
    jit_out = subprocess.run([str(q), '-accel', 'tcg', '-M', 'none', '-display', 'none',
                              '-S', '-qmp', 'stdio'],
                             input=jit_in, capture_output=True, text=True, timeout=30).stdout
    assert 'hot-data-writes: 64' in jit_out, jit_out
    checks['tcg_hot_data_pages'] = 'default 64'

    # 1. Boot sector check: Quiet SeaBIOS + APM 1.2 + rb-battery + rb-wifi-pci + -display retroboot
    with tempfile.TemporaryDirectory(prefix='rb-x86-verify-') as tmpd:
        tmp = Path(tmpd)
        boot_img = tmp / 'boot.img'
        make_probe_boot_sector(boot_img)

        disp_sock = tmp / 'display.sock'
        pwr_sock = tmp / 'power.sock'
        ap_sock = tmp / 'airport.sock'
        qmp_sock = tmp / 'qmp.sock'

        disp_srv = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        disp_srv.bind(str(disp_sock))
        disp_srv.listen(1)
        disp_srv.settimeout(15)

        pwr_srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        pwr_srv.bind(str(pwr_sock))
        pwr_srv.listen(1)
        pwr_srv.settimeout(15)

        ap_srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        ap_srv.bind(str(ap_sock))
        ap_srv.listen(1)
        ap_srv.settimeout(15)

        fwd_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        fwd_srv.bind(('127.0.0.1', 0))
        fwd_srv.listen(1)
        fwd_port = fwd_srv.getsockname()[1]

        ap_seen = []
        pwr_seen = []
        stop_ev = threading.Event()
        ready_ev = threading.Event()

        def pwr_thread():
            c, _ = pwr_srv.accept()
            c.settimeout(5)
            f = c.makefile('r')
            pwr_seen.append(json.loads(f.readline()))
            c.sendall(b'{"type":"hello","version":1}\n')
            c.sendall(b'{"type":"battery","present":true,"ac":false,"charging":false,'
                      b'"percent":67,"time_to_empty_min":120,"voltage_mv":11400}\n')
            ready_ev.set()
            stop_ev.wait(timeout=15)
            c.close()

        def ap_thread():
            c, _ = ap_srv.accept()
            c.settimeout(5)
            f = c.makefile('r')
            ap_seen.append(json.loads(f.readline()))
            ap_seen.append(json.loads(f.readline()))
            c.sendall(b'{"type":"hello","version":1,"backend":"mock"}\n')
            stop_ev.wait(timeout=15)
            c.close()

        pt = threading.Thread(target=pwr_thread, daemon=True)
        at = threading.Thread(target=ap_thread, daemon=True)
        pt.start()
        at.start()

        cmd = [
            str(q), '-M', 'pc', '-m', '64', '-cpu', 'pentium2,x-rb-irq-poll=on',
            '-L', str(share), '-bios', str(share / 'bios-256k.bin'),
            '-acpitable', f'file={share / "acpi-rb-battery.aml"}',
            '-vga', 'std',
            '-device', 'voodoo2,id=v2,gl=off',
            '-device', 'usb-ehci', '-device', 'usb-tablet',
            '-device', 'sb16', '-device', 'pcnet',
            '-chardev', f'socket,id=power0,path={pwr_sock},reconnect-ms=1000',
            '-device', 'rb-battery,id=bat0,chardev=power0',
            '-chardev', f'socket,id=ap0,path={ap_sock},reconnect-ms=1000',
            '-netdev', f'user,id=wifi0,guestfwd=tcp:10.0.2.4:445-tcp:127.0.0.1:{fwd_port}',
            '-device', 'rb-wifi-pci,id=wifi0,netdev=wifi0,chardev=ap0',
            '-drive', f'file={boot_img},format=raw,if=ide,index=0',
            '-boot', 'c',
            '-display', f'retroboot,socket={disp_sock}',
            '-qmp', f'unix:{qmp_sock},server=on,wait=off',
            '-S',
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env={**os.environ, 'RETROBOOT_SESSION': 'x86-verify'})
        try:
            dconn, _ = disp_srv.accept()
            dconn.settimeout(10)

            def recv_rbd():
                data, anc, _, _ = dconn.recvmsg(65536, socket.CMSG_SPACE(16))
                fds = array.array('i')
                for level, kind, cdata in anc:
                    if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                        fds.frombytes(cdata[:len(cdata) - len(cdata) % 4])
                mtype, length = struct.unpack_from('=II', data)
                assert length == len(data) - 8
                return mtype, data[8:], list(fds)

            mtype, payload, _ = recv_rbd()
            assert mtype == 1
            ver_num, pid = struct.unpack_from('=II', payload)
            assert ver_num == 1 and pid == proc.pid
            mtype, payload, fds = recv_rbd()
            assert mtype == 2 and len(fds) == 1
            w, h, stride, fmt, size = struct.unpack_from('=IIIIQ', payload)
            assert fmt == 0x34325258 and os.fstat(fds[0]).st_size == size
            assert fcntl.fcntl(fds[0], 1034) & 0x6 == 0x6
            os.close(fds[0])
            dconn.send(struct.pack('=IIii', 22, 8, 12, -16))
            dconn.send(struct.pack('=III', 23, 4, 0))

            ready_ev.wait(timeout=10)
            deadline = time.monotonic() + 5
            while (len(pwr_seen) < 1 or len(ap_seen) < 2) and time.monotonic() < deadline:
                time.sleep(0.05)
            assert pwr_seen and pwr_seen[0].get('battery') is True, pwr_seen
            assert ap_seen and ap_seen[0].get('type') == 'hello', ap_seen

            qmp = QMP(qmp_sock)
            # Let battery report settle before guest queries APM
            time.sleep(0.2)
            qmp('cont')
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if (xp_u32(qmp, 0x0514) >> 16) == 0xbeef:
                    break
                time.sleep(0.05)
            w0 = xp_u32(qmp, 0x0500)
            w1 = xp_u32(qmp, 0x0504)
            w2 = xp_u32(qmp, 0x0508)
            w3 = xp_u32(qmp, 0x050c)
            w4 = xp_u32(qmp, 0x0510)
            w5 = xp_u32(qmp, 0x0514)
            assert (w5 >> 16) == 0xbeef, f'boot probe did not complete: {hex(w5)}'
            vga_nonblank = w0 & 0xffff
            apm_ver = w0 >> 16
            apm_sig = w1 & 0xffff
            apm_530a_bx = w2 & 0xffff
            apm_530a_cx = w2 >> 16
            apm_530a_dx = w3 & 0xffff
            apm_530a_si = w3 >> 16
            apm_530b_bx = w4 & 0xffff
            apm_530b_cf = w4 >> 16
            apm_5310_bl = w5 & 0xff

            assert vga_nonblank == 0, f'SeaBIOS left {vga_nonblank} non-blank VGA chars!'
            assert apm_ver == 0x0102 and apm_sig == 0x504d, (hex(apm_ver), hex(apm_sig))
            assert apm_530a_bx == 0x0000, hex(apm_530a_bx)  # AC offline, status high
            assert (apm_530a_cx & 0xff) == 67, hex(apm_530a_cx)  # 67%
            assert apm_530a_dx == 7200, apm_530a_dx  # 120 min = 7200 s
            assert apm_530a_si == 1, apm_530a_si
            assert apm_530b_cf == 0 and apm_530b_bx == 0x0009, (hex(apm_530b_cf), hex(apm_530b_bx))
            assert apm_5310_bl == 1, apm_5310_bl

            bat_stat = qmp('qom-get', path='/machine/peripheral/bat0', property='battery-status')
            assert 'present=1 ac=0 charging=0 percent=67' in bat_stat, bat_stat
            wifi_stat = qmp('qom-get', path='/machine/peripheral/wifi0', property='wifi-status')
            assert 'model=orinoco pci=11c1:ab20 bridge=1' in wifi_stat, wifi_stat
            qtree = qmp('human-monitor-command', **{'command-line': 'info qtree'})
            assert 'dev: vmmouse' in qtree, 'vmmouse missing from -M pc tree'

            checks['quiet_seabios'] = 'pass (0 non-blank VGA cells)'
            checks['rb_battery_apm_acpi'] = bat_stat
            checks['rb_wifi_pci_orinoco'] = wifi_stat
            checks['display_retroboot'] = [w, h]
            qmp.close()
            dconn.close()
        except Exception:
            if proc.poll() is not None:
                sys.stderr.write(f'QEMU exited ({proc.returncode}): {proc.stderr.read()}\n')
            raise
        finally:
            stop_ev.set()
            proc.terminate()
            proc.wait(timeout=10)
            pt.join(timeout=2)
            at.join(timeout=2)
            disp_srv.close()
            pwr_srv.close()
            ap_srv.close()
            fwd_srv.close()

    # 2. Voodoo2 3D render + VGA passthrough mux + screendump (gl=off, plus gl=on if requested)
    gl_modes = ['off']
    if os.environ.get('RETROBOOT_X86_TEST_GL') == '1':
        gl_modes.append('on')

    for mode in gl_modes:
        with tempfile.TemporaryDirectory(prefix=f'rb-x86-v2-{mode}-') as tmpd:
            tmp = Path(tmpd)
            boot_img = tmp / 'v2boot.img'
            make_voodoo2_boot_sector(boot_img)
            qmp_sock = tmp / 'qmp.sock'
            ppm = tmp / 'shot.ppm'
            cmd = [
                str(q), '-M', 'pc', '-m', '64',
                '-L', str(share), '-bios', str(share / 'bios-256k.bin'),
                '-vga', 'std',
                '-device', f'voodoo2,id=v2,gl={mode}',
                '-device', 'rb-wifi-pci,id=w2,model=prism25',
                '-drive', f'file={boot_img},format=raw,if=ide,index=0',
                '-boot', 'c', '-display', 'none',
                '-qmp', f'unix:{qmp_sock},server=on,wait=off',
            ]
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                qmp = QMP(qmp_sock)
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if (xp_u32(qmp, 0x0520) & 0xffff) in (0xcafe, 0xdead):
                        break
                    time.sleep(0.05)
                sig = xp_u32(qmp, 0x0520) & 0xffff
                assert sig == 0xcafe, f'voodoo2 boot sector failed ({hex(sig)})'

                stats = qmp('qom-get', path='/machine/peripheral/v2', property='gl-stats')
                assert 'swaps=1' in stats and 'tris=1' in stats, stats
                if mode == 'on':
                    assert stats.startswith('gl=on '), f'Expected hardware EGL active: {stats}'
                    assert 'drawn=1 ' in stats, stats
                else:
                    assert stats.startswith('gl=off '), stats
                    assert 'fallback=1 ' in stats, stats

                qmp('screendump', filename=str(ppm))
                raw = ppm.read_bytes()
                hdr_end = raw.find(b'\n255\n')
                assert hdr_end > 0, 'invalid PPM header'
                hdr = raw[:hdr_end].decode()
                assert '640 480' in hdr, hdr
                pixels = raw[hdr_end + 5:]
                assert len(pixels) == 640 * 480 * 3
                # Center pixel (320, 200) must be green (inside triangle)
                c_off = (200 * 640 + 320) * 3
                r, g, b = pixels[c_off], pixels[c_off + 1], pixels[c_off + 2]
                assert g > 200 and r < 40 and b < 40, f'center pixel not green: {(r, g, b)}'
                # Corner pixel (10, 10) must be blue (fastfill color1=0x000000FF)
                b_off = (10 * 640 + 10) * 3
                r0, g0, b0 = pixels[b_off], pixels[b_off + 1], pixels[b_off + 2]
                assert b0 > 200 and r0 < 40 and g0 < 40, f'corner pixel not blue: {(r0, g0, b0)}'

                checks[f'voodoo2_gl_{mode}'] = stats
                if mode == 'off':
                    w2_stat = qmp('qom-get', path='/machine/peripheral/w2', property='wifi-status')
                    assert 'model=prism25 pci=1260:3873' in w2_stat, w2_stat
                    checks['rb_wifi_pci_prism25'] = w2_stat
                qmp.close()
            except Exception:
                if proc.poll() is not None:
                    sys.stderr.write(f'QEMU v2 exited ({proc.returncode}): {proc.stderr.read()}\n')
                raise
            finally:
                proc.terminate()
                proc.wait(timeout=10)

    # 3. Clean APM 1.2 power-off under -M pc,acpi=off via rb-battery command port
    with tempfile.TemporaryDirectory(prefix='rb-x86-apm-off-') as tmpd:
        boot_img = Path(tmpd) / 'apmoff.img'
        # cli; xor ax,ax; mov ds,ax; mov ss,ax; mov sp,0x7000
        # INT 15h AX=5300h BX=0; AX=5301h BX=0; AX=5307h BX=1 CX=3; hlt; jmp -3
        code = (
            b'\xfa\x31\xc0\x8e\xd8\x8e\xd0\xbc\x00\x70\xfb'
            b'\xb8\x00\x53\x31\xdb\xcd\x15'
            b'\xb8\x01\x53\x31\xdb\xcd\x15'
            b'\xb8\x07\x53\xbb\x01\x00\xb9\x03\x00\xcd\x15'
            b'\xf4\xeb\xfd'
        )
        sector = bytearray(512)
        sector[:len(code)] = code
        sector[510:512] = b'\x55\xaa'
        boot_img.write_bytes(bytes(sector))
        r = subprocess.run([
            str(q), '-M', 'pc,acpi=off', '-m', '16',
            '-L', str(share), '-bios', str(share / 'bios-256k.bin'),
            '-device', 'rb-battery,id=bat0',
            '-drive', f'file={boot_img},format=raw,if=ide,index=0',
            '-boot', 'c', '-nic', 'none', '-display', 'none',
        ], capture_output=True, text=True, timeout=15)
        assert r.returncode == 0, f'APM poweroff under acpi=off failed ({r.returncode}): {r.stderr}'
        checks['rb_battery_apm_poweroff_acpi_off'] = 'rc=0'

    checks['runtime_qualification'] = 'synthetic-boot-sector-verified'
    print(json.dumps(checks, indent=2))


if __name__ == '__main__':
    main()
