#!/usr/bin/env python3
"""Verify the Power Mac G5 (linux-ppc64-g5) package contract."""
import array
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time

root = Path(__file__).resolve().parents[2]
p = Path(sys.argv[1]).resolve()
q = p / 'bin/qemu-system-ppc64'
lock = json.loads((root / 'emulator/manifests/g5.lock.json').read_text())


def output(*args: str) -> str:
    return subprocess.check_output([str(q), *args], text=True, stderr=subprocess.STDOUT)


def main() -> None:
    checks = {}
    ver = output('--version').splitlines()[0]
    assert '11.1' in ver, ver
    checks['version'] = ver

    assert 'mac99' in output('-machine', 'help')
    assert 'retroboot' in output('-display', 'help')

    assert 'hostdevice=' in output('-device', 'usb-host,help')
    for dev in ('ati-radeon9800', 'ati-vga', 'VGA', 'virtio-9p-pci', 'usb-tablet', 'sungem'):
        output('-device', f'{dev},help')

    ati_help = output('-device', 'ati-radeon9800,help')
    assert 'gl=<str>' in ati_help, ati_help
    rv100_help = output('-device', 'ati-vga,help')
    assert 'gl=<OnOffAuto>' in rv100_help or 'gl=<bool/on/off/auto>' in rv100_help or 'gl=<' in rv100_help, rv100_help
    assert 'host-resize=<bool>' in output('-device', 'VGA,help')

    for name, spec in lock['firmware'].items():
        fw = p / 'share/qemu' / name
        assert fw.is_file(), f'missing {fw}'
        got = hashlib.sha256(fw.read_bytes()).hexdigest()
        assert got == spec['sha256'], f'{name} sha256 {got} != {spec["sha256"]}'
        assert fw.stat().st_size == spec['bytes'], f'{name} size mismatch'
    checks['firmware'] = 'pass'

    if (p / 'manifest.json').is_file():
        m = json.loads((p / 'manifest.json').read_text())
        for feat in ('macosx-vga-edid-1', 'g5-runtime-1', 'g5-qemu-11.1-1', 'g5-firmware-1',
                     'g5-ati-r350-egl-1', 'g5-ati-rv100-egl-1',
                     'g5-ati-r350-ptolemy-1', 'g5-ati-rv100-tex-eviction-1',
                     'display-retroboot', 'display-cursor-1'):
            assert feat in m.get('features', []), feat
        assert m.get('sources', {}).get('package_revision') == lock.get('package_revision')
        assert m.get('sources', {}).get('patches') == lock.get('patches')
        for rel, spec in m['files'].items():
            assert hashlib.sha256((p / rel).read_bytes()).hexdigest() == spec['sha256'], rel
        checks['manifest_features'] = m['features']

    # Verify -display retroboot socket handshake, RESIZE, relative pointer, and gamepad
    with tempfile.TemporaryDirectory(prefix='retroboot-g5-') as tmp:
        path = Path(tmp) / 'display.sock'
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        listener.bind(str(path))
        listener.listen(1)
        listener.settimeout(10)
        args = [
            str(q), '-M', 'mac99,via=pmu', '-cpu', '970fx', '-m', '512',
            '-bios', str(p / 'share/qemu/openbios-ppc64-g5'),
            '-L', str(p / 'share/qemu'),
            '-vga', 'std', '-global', 'VGA.host-resize=on',
            '-display', f'retroboot,socket={path}',
            '-qmp', f'unix:{tmp}/qmp.sock,server=on,wait=off',
            '-S',
        ]
        proc = subprocess.Popen(args, stderr=subprocess.PIPE, text=True,
                                env={**os.environ, 'RETROBOOT_SESSION': 'g5-verify'})
        def recv(conn):
            data, anc, _, _ = conn.recvmsg(65536, socket.CMSG_SPACE(16))
            fds = array.array('i')
            for level, kind, cdata in anc:
                if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                    fds.frombytes(cdata[:len(cdata) - len(cdata) % 4])
            mtype, length = struct.unpack_from('=II', data)
            assert length == len(data) - 8, (mtype, length, len(data))
            return mtype, data[8:], list(fds)

        try:
            conn, _ = listener.accept()
            conn.settimeout(10)
            mtype, payload, _ = recv(conn)
            assert mtype == 1, mtype
            ver_num, pid = struct.unpack_from('=II', payload)
            assert ver_num == 1 and pid == proc.pid
            assert payload[8:48].split(b'\0')[0] == b'g5-verify'

            mtype, payload, fds = recv(conn)
            assert mtype == 2 and len(fds) == 1
            w, h, stride, fmt, size = struct.unpack_from('=IIIIQ', payload)
            assert fmt == 0x34325258 and stride >= w * 4 and size >= stride * h
            assert os.fstat(fds[0]).st_size == size
            assert fcntl.fcntl(fds[0], 1034) & 0x6 == 0x6
            os.close(fds[0])

            events = []
            while len(events) < 2:
                mtype, payload, _ = recv(conn)
                if mtype == 4:
                    events.append(json.loads(payload)['event'])
            assert events == ['clock', 'pointer-mode'], events

            conn.send(struct.pack('=IIii', 22, 8, -32, 48))
            conn.send(struct.pack('=III', 23, 4, 0))
            conn.send(struct.pack('=IIII', 19, 8, 1024, 768))
            while True:
                mtype, payload, _ = recv(conn)
                if mtype in (3, 5, 6):
                    continue
                ev = json.loads(payload)
                assert mtype == 4 and ev['event'] == 'resize-request' and ev['method'] == 'ui-info', ev
                break

            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as qc:
                qc.settimeout(10)
                qc.connect(f'{tmp}/qmp.sock')
                f = qc.makefile('rw')
                json.loads(f.readline())
                for cmd in ('qmp_capabilities', 'query-status'):
                    f.write(json.dumps({'execute': cmd}) + '\n')
                    f.flush()
                    reply = json.loads(f.readline())
                    assert 'return' in reply, reply

            conn.close()
            checks['display_socket'] = [w, h]
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            listener.close()

    if os.environ.get('RETROBOOT_G5_TEST_GL') == '1':
        def probe_gl(dev_spec: str, dev_id: str) -> dict:
            with tempfile.TemporaryDirectory(prefix='retroboot-g5-gl-') as tmp:
                args = [
                    str(q), '-M', 'mac99,via=pmu', '-cpu', '970fx', '-m', '512',
                    '-bios', str(p / 'share/qemu/openbios-ppc64-g5'),
                    '-L', str(p / 'share/qemu'),
                    '-vga', 'none', '-device', f'{dev_spec},id={dev_id}',
                    '-display', 'none',
                    '-qmp', f'unix:{tmp}/qmp.sock,server=on,wait=off', '-S',
                ]
                proc = subprocess.Popen(args, stderr=subprocess.PIPE, text=True)
                try:
                    for _ in range(100):
                        if os.path.exists(f'{tmp}/qmp.sock'):
                            break
                        time.sleep(0.05)
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as qc:
                        qc.settimeout(10)
                        qc.connect(f'{tmp}/qmp.sock')
                        f = qc.makefile('rw')
                        json.loads(f.readline())
                        f.write(json.dumps({'execute': 'qmp_capabilities'}) + '\n'); f.flush(); json.loads(f.readline())
                        f.write(json.dumps({'execute': 'qom-get', 'arguments': {'path': f'/machine/peripheral/{dev_id}', 'property': 'gl-stats'}}) + '\n'); f.flush()
                        return json.loads(f.readline())
                finally:
                    proc.terminate(); proc.wait(timeout=10)

        checks['ati_r350_gl'] = probe_gl('ati-radeon9800,gl=fast', 'r9800')
        rv100_stats = probe_gl('ati-vga,model=rv100,gl=on,rombar=0', 'rv100')
        rv100_text = str(rv100_stats.get('return', ''))
        assert 'tex_live=' in rv100_text and 'tex_evictions=' in rv100_text, rv100_stats
        checks['ati_rv100_gl'] = rv100_stats

    checks['runtime_qualification'] = 'not run'
    print(json.dumps(checks, indent=2))


if __name__ == '__main__':
    main()
