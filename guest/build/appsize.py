#!/usr/bin/env python3
"""Set application memory in a stopped HFS+ guest disk.

    appsize.py IMAGE "System Folder:Control Panels:Appearance" --preferred-k 4096 [--min-k N]
    appsize.py IMAGE "Games:Quake:Quake" --use-suggested

--preferred-k edits the SIZE -1 resource, e.g. to give the Appearance control
panel room for theme collections. Some apps have separate Finder overrides.
--use-suggested copies SIZE -1's preferred bytes into existing SIZE 0 and 1
overrides. Finder may add an allowance for virtual memory to the displayed
values. Use the stored values to avoid counting the allowance twice.

Needs root (rb-dev). The hfsplus helpers write fixed-size fields in place.
"""
import argparse
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'guestprep'))
from rbguestprep import hfsplus, prep  # noqa: E402


def size_changes(fork, *, preferred_k=None, min_k=None, use_suggested=False):
    """Validate all target records before changing any of them."""
    target_ids = (-1, 0, 1) if use_suggested else (-1,)
    sizes = {}
    for rtype, rid, _name, pos, data in hfsplus.parse_resource_fork(fork):
        if rtype != 'SIZE' or rid not in target_ids:
            continue
        if rid in sizes or len(data) < 10:
            raise ValueError(f'invalid SIZE {rid} resource')
        # Skip the flags and retain the fork-relative offset of the preferred size.
        sizes[rid] = (pos + 2, *struct.unpack_from('>II', data, 2))
    if -1 not in sizes:
        raise ValueError('no SIZE -1 resource')
    pos, pref, minimum = sizes[-1]
    if use_suggested:
        if not pref or minimum > pref:
            raise ValueError('invalid suggested size')
        changes, overrides = [], {}
        for rid in (0, 1):
            if rid not in sizes:
                continue
            at, old, low = sizes[rid]
            if low > pref:
                raise ValueError(f'SIZE {rid} minimum above suggested size')
            overrides[rid] = [old // 1024, pref // 1024]
            if old != pref:
                changes.append((at, struct.pack('>I', pref)))
        if not overrides:
            raise ValueError('no Finder SIZE 0 or 1 overrides')
        return changes, {'override_preferred_k': overrides}
    new_pref = preferred_k * 1024
    new_min = min_k * 1024 if min_k else minimum
    if new_min > new_pref:
        raise ValueError('minimum above preferred')
    return [(pos, struct.pack('>II', new_pref, new_min))], {
        'preferred_k': [pref // 1024, new_pref // 1024],
        'min_k': [minimum // 1024, new_min // 1024],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('image')
    ap.add_argument('path', help='Mac path below the volume root')
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--preferred-k', type=int, help='set preferred size in SIZE -1, in KiB')
    mode.add_argument('--use-suggested', action='store_true', help='set Finder overrides to the suggested size')
    ap.add_argument('--min-k', type=int)
    a = ap.parse_args()
    if a.use_suggested and a.min_k is not None:
        ap.error('--min-k requires --preferred-k')
    with hfsplus.Volume(a.image, writable=True) as vol:
        rec = vol.lookup(a.path.split(':'))
        fork = vol.read_fork(rec, 'rsrc')
        try:
            changes, result = size_changes(fork, preferred_k=a.preferred_k, min_k=a.min_k,
                                           use_suggested=a.use_suggested)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        for pos, data in changes:
            vol.write_fork_in_place(rec, 'rsrc', pos, data)
        vol.flush()
    ok, out, _ = prep.fsck_verify(a.image)
    if not ok:
        raise SystemExit('volume check failed: ' + out[-300:])
    print(json.dumps({'path': a.path, **result}))


if __name__ == '__main__':
    main()
