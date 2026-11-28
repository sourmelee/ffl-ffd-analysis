#!/usr/bin/env python3
"""save_edit.py — inspect and edit the original game's ``save.bin`` (``ffd/formats/save_edit.py``).

    python tools/save_edit.py info  save.bin
    python tools/save_edit.py dump  save.bin --slot 0 [-o slot0.json]
    python tools/save_edit.py apply save.bin --slot 0 patch.json -o edited.bin
    python tools/save_edit.py set   save.bin --slot 0 gil.0=5000 members.0.name=Sol -o edited.bin
    python tools/save_edit.py copy-slot  save.bin --src 0 --dst 3 -o edited.bin
    python tools/save_edit.py clear-slot save.bin --slot 3 -o edited.bin
    python tools/save_edit.py selftest [--n 60] [--arm]

A patch is the ``dump`` JSON, whole or partial: objects merge key by key; a list is replaced
unless the patch gives an object with index keys (``{"members": {"0": {"hp": 999}}}``).
``set`` paths use the same keys (``bags.0.quantities.17=99``); values are JSON, else strings.
Output goes to ``-o``; the input is only rewritten with ``--in-place`` (a ``.bak`` copy is
kept first).  Every write recomputes the slot's checksum(s).

``selftest`` checks the codec: exact round trips on random records and on writer output
(every byte the game writes is covered), then random field edits loaded back through
``GetGameData`` — the model, or with ``--arm`` the original under emulation — must land in
the GameClass field the game uses.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from ffd.formats import android_save as AS  # noqa: E402
from ffd.formats import save_edit as E  # noqa: E402


# --------------------------------------------------------------------- patches ----
def merge(base, patch, path='$'):
    """Deep merge (see the module doc)."""
    if isinstance(base, dict) and isinstance(patch, dict):
        out = dict(base)
        for k, v in patch.items():
            out[k] = merge(base[k], v, f'{path}.{k}') if k in base else v
        return out
    if isinstance(base, list) and isinstance(patch, dict):
        out = list(base)
        for k, v in patch.items():
            try:
                i = int(k)
            except ValueError:
                raise E.SaveEditError(f'{path}: list index expected, got {k!r}') from None
            if not 0 <= i < len(out):
                raise E.SaveEditError(f'{path}[{i}]: index outside 0..{len(out) - 1}')
            out[i] = merge(out[i], v, f'{path}[{i}]')
        return out
    return patch


def set_path(d, path, value):
    """``a.b.3.c=value`` → a nested patch applied with :func:`merge`."""
    keys = path.split('.')
    patch = value
    for k in reversed(keys):
        patch = {k: patch}
    return merge(d, patch)


def parse_value(text):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


# ------------------------------------------------------------------------- IO ----
def _write(f, args, original):
    if args.in_place:
        out = args.save
    elif args.out:
        if E.same_file(args.out, args.save):
            raise E.SaveEditError('refusing to overwrite the input without --in-place')
        out = args.out
    else:
        raise E.SaveEditError('give -o OUT (or --in-place)')
    backup = E.write_edited_file(out, f.data, original=original if args.in_place else None)
    print(f'unchanged {out}' if args.in_place and backup is None else
          f'wrote {out}' + (f' (backup {backup})' if backup else ''))


def cmd_info(args):
    f = E.SaveFile.load(args.save)
    h = f.header()
    print(f"{args.save}: {len(f.data)} bytes, magic {h['magic']!r}, byte5 {h['byte5']}, "
          f"last slot {h['last_slot']}, purchases {h['purchases']}")
    for s in range(E.FILE_SLOTS):
        print(f'slot {s:2}: {f.summary(s)}')
    return 0


def cmd_dump(args):
    f = E.SaveFile.load(args.save)
    text = json.dumps(f.decode(args.slot), ensure_ascii=False, indent=1)
    if args.out:
        if E.same_file(args.out, args.save):
            raise E.SaveEditError('choose a different output path for the JSON dump')
        E.write_edited_file(args.out, (text + '\n').encode('utf-8'))
        print(f'wrote {args.out}')
    else:
        print(text)
    return 0


def _edit(args, fn):
    f = E.SaveFile.load(args.save)
    original = bytes(f.data)
    d = fn(f.decode(args.slot))
    f.encode(args.slot, d)
    _write(f, args, original)
    return 0


def cmd_apply(args):
    with open(args.patch, encoding='utf-8') as fh:
        patch = json.load(fh)
    return _edit(args, lambda d: merge(d, patch))


def cmd_set(args):
    def fn(d):
        for a in args.assign:
            if '=' not in a:
                raise E.SaveEditError(f'{a!r}: expected path=value')
            k, v = a.split('=', 1)
            d = set_path(d, k, parse_value(v))
        return d
    return _edit(args, fn)


def cmd_copy(args):
    f = E.SaveFile.load(args.save)
    original = bytes(f.data)
    f.copy_slot(args.src, args.dst)
    _write(f, args, original)
    return 0


def cmd_clear(args):
    f = E.SaveFile.load(args.save)
    original = bytes(f.data)
    f.clear_slot(args.slot)
    _write(f, args, original)
    return 0


# -------------------------------------------------------------------- selftest ----
def _gc_image():
    img = bytearray(0x4e000)
    for i in range(AS.MEMBERS):
        m = AS.MEMBER_BASE + i * AS.MEMBER_SIZE
        img[m + 0x30] = i
        struct.pack_into('<h', img, m + 0x302, 6)
        struct.pack_into('<ii', img, m + 0x1f0, 0x7fffffff, 0x7fffffff)
    return img


def _s8(v):
    return v - 0x100 if v >= 0x80 else v


#: edit generators: (path, random value, GameClass (offset, fmt), expected value transform)
def _edits(r):
    m = lambda i: AS.MEMBER_BASE + i * AS.MEMBER_SIZE  # noqa: E731
    b, i, k, s = r.randrange(3), r.randrange(24), r.randrange(640), r.randrange(8)
    item, e = r.randrange(640), r.randrange(5)
    return [
        (f'gil.{b}', r.randrange(1 << 32), (0x21488 + 4 * b, '<I'), None),
        ('story_bank', r.randrange(256), (AS.FC + 0xe464, '<i'), _s8),
        ('party_side', r.randrange(3), (0x21424, '<i'), None),
        (f'parties.{b}.{s}', r.randrange(-1, 24), (0x21428 + 0x20 * b + 4 * s, '<i'), None),
        ('bag_in_use', r.randrange(3), (0x21730, '<i'), None),
        (f'bags.{b}.quantities.{item}', r.randrange(1, 100), (0x21734 + 0xa00 * b + 4 * item, '<I'), None),
        (f'members.{i}.exp', r.randrange(1 << 32), (m(i) + 0x38, '<I'), None),
        (f'members.{i}.hp', r.randrange(0, 0x8000), (m(i) + 0x118, '<i'), None),
        (f'members.{i}.job', r.randrange(256), (m(i) + 0x34, '<B'), None),
        (f'members.{i}.equipment.{e}', r.randrange(1 << 16), (m(i) + 0x4e + 2 * e, '<H'), None),
        ('map_id', r.randrange(-0x8000, 0x8000), (0x42ce0, '<i'), None),
        ('memory.2', r.randrange(256), (0x4deb8 + 4, '<I'), None),
        (f'event_vm.vars.3.{k % 24}', r.randrange(-(1 << 31), 1 << 31), (AS.FC + 0xf1ac + 4 * (k % 24), '<i'), None),
        (f'members.{i}.name', 'Edit' + str(r.randrange(1000)), (m(i), 'name'), None),
        ('memory.0', k % 256, (0x4deb4, '<I'), None),
    ]


def _load(rec, arm, oracle):
    if arm:
        import save_oracle as SO
        buf = bytearray(AS.SUSPEND_SIZE)
        buf[:AS.SAVE_SIZE] = rec
        abil = {a: 1 for a in range(1, 256)}
        ret, gca, _h, gc_addr, _img = SO.run_get(oracle, _gc_image(), buf, abil)
        return ret, gca
    gc = _gc_image()
    return AS.get_game_data(gc, bytearray(rec), 0, lambda a: 1), gc


def cmd_selftest(args):
    import save_oracle as SO
    r = random.Random(args.seed)
    oracle = SO.Oracle() if args.arm else None
    bad = 0
    for case in range(args.n):
        # 1. any record: decode → encode over itself is the identity
        rec = bytearray(r.randbytes(AS.SAVE_SIZE))
        if E.encode_record(E.decode_record(rec), rec) != rec[:AS.CHECKSUM] + bytes([AS.checksum(rec)]):
            bad += 1
            print(f'case {case}: identity round trip failed')
        # 2. writer output: every written byte is covered
        img = SO.rand_image(r)
        w = bytearray(AS.SUSPEND_SIZE)
        AS.set_game_data(img, w, (126, 1, 2, 3, 4, 5))
        w = w[:AS.SAVE_SIZE]
        again = E.encode_record(E.decode_record(w), bytes(AS.SAVE_SIZE))
        if again != w:
            diff = [hex(j) for j in range(AS.SAVE_SIZE) if again[j] != w[j]]
            bad += 1
            print(f'case {case}: coverage — bytes not reproduced {diff[:8]}')
        # 3. edits land where the game reads them
        img = SO.sparse_image(r)
        base = bytearray(AS.SUSPEND_SIZE)
        AS.set_game_data(img, base, (126, 0, 1, 0, 0, 0))
        base = base[:AS.SAVE_SIZE]
        d = E.decode_record(base)
        chosen = r.sample(_edits(r), 5)
        for path, val, _loc, _tf in chosen:
            if val is not None:
                d = set_path(d, path, val)
        rec = E.encode_record(d, base)
        ret, gc = _load(rec, args.arm, oracle)
        if ret != 1:
            bad += 1
            print(f'case {case}: edited record refused by GetGameData')
            continue
        for path, val, loc, tf in chosen:
            off, fmt = loc
            if fmt == 'name':
                got = bytes(gc[off:off + len(val) + 1])
                exp = val.encode() + b'\0'
            else:
                got = struct.unpack_from(fmt, gc, off)[0]
                exp = tf(val) if tf else val
            if got != exp:
                bad += 1
                print(f'case {case}: {path}={val!r} loaded as {got!r} (expected {exp!r})')
    print(f"selftest: {args.n} cases × 3 checks{' (ARM loader)' if args.arm else ''}, {bad} failures")
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)

    def out_args(p):
        target = p.add_mutually_exclusive_group()
        target.add_argument('-o', '--out')
        target.add_argument('--in-place', action='store_true')

    p = sub.add_parser('info'); p.add_argument('save')
    p = sub.add_parser('dump'); p.add_argument('save'); p.add_argument('--slot', type=int, default=0)
    p.add_argument('-o', '--out')
    p = sub.add_parser('apply'); p.add_argument('save'); p.add_argument('--slot', type=int, required=True)
    p.add_argument('patch'); out_args(p)
    p = sub.add_parser('set'); p.add_argument('save'); p.add_argument('--slot', type=int, required=True)
    p.add_argument('assign', nargs='+'); out_args(p)
    p = sub.add_parser('copy-slot'); p.add_argument('save'); p.add_argument('--src', type=int, required=True)
    p.add_argument('--dst', type=int, required=True); out_args(p)
    p = sub.add_parser('clear-slot'); p.add_argument('save'); p.add_argument('--slot', type=int, required=True)
    out_args(p)
    p = sub.add_parser('selftest'); p.add_argument('--n', type=int, default=60)
    p.add_argument('--seed', type=int, default=1); p.add_argument('--arm', action='store_true')
    a = ap.parse_args(argv)
    fn = {'info': cmd_info, 'dump': cmd_dump, 'apply': cmd_apply, 'set': cmd_set,
          'copy-slot': cmd_copy, 'clear-slot': cmd_clear, 'selftest': cmd_selftest}[a.cmd]
    try:
        return fn(a)
    except E.SaveEditError as e:
        print(f'error: {e}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
