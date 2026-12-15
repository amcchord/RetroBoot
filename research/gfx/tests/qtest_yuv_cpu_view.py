#!/usr/bin/env python3
"""YUV byte-layout and default-off legacy-view contracts, including negatives."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--qemu', required=True)
    p.add_argument('--support', required=True)
    args = p.parse_args()
    results = []
    with tempfile.TemporaryDirectory(prefix='rb-yuv-view-') as temporary:
        for coherent in (False, True):
            for native, compat, negative in ((False, None, False),
                                              (False, 'on', False),
                                              (True, 'on', False),
                                              (True, 'off', True)):
                target = Path(temporary) / (str(len(results)) + '.json')
                argv = [sys.executable, str(Path(__file__).with_name('qtest_yuv422.py')),
                        '--qemu', args.qemu, '--support', args.support,
                        '--json', str(target)]
                if coherent:
                    argv += ['--coherent']
                if native:
                    argv += ['--native-view']
                if compat:
                    argv += ['--compat', compat]
                completed = subprocess.run(argv, text=True, capture_output=True, timeout=30)
                record = json.loads(target.read_text())
                rgb = [c for c in record['cases'] if c['kind'] == 'RGB']
                yuv = [c for c in record['cases'] if c['kind'] == 'YUV']
                assert len(rgb) == 32 and len(yuv) == 64, record
                assert all(c['pass'] for c in rgb), record
                if negative:
                    assert completed.returncode == 1 and record['failures'] == 64, record
                    assert all(not c['pass'] for c in yuv), record
                else:
                    assert completed.returncode == 0 and record['failures'] == 0, record
                results.append({'coherent': coherent, 'native_view': native,
                                'compat': compat, 'expected_negative': negative,
                                'cases': len(record['cases']), 'pass': True})
    print(json.dumps({'contracts': results, 'pass': True}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
