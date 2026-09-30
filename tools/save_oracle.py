#!/usr/bin/env python3
"""save_oracle.py — the ORIGINAL FFD engine's save-record writer / reader under emulation.

Families (run natively in the user's own ``libjniproxy.so`` under Unicorn, diffed against
``ffd/formats/android_save.py``):

* ``set`` — ``GameClass::SetGameData`` with ``SetMemberData``, ``FieldClass::SaveData`` and
  the flag / variable accessors native: the whole record (pre-filled with noise, so an
  unwritten byte shows) and the whole GameClass image afterwards are compared;
* ``get`` — ``GameClass::GetGameData`` with ``ReadMemberData``, ``FieldClass::LoadData`` and
  the accessors native (``SetJobStatus`` / ``InitMemberAbilitySlot`` / ``LoadStoryGameData``
  / the sound volumes / ``SetFixScreen`` / the debug prints recorded): return value, the whole
  GameClass image and the hook sequence are compared.  Records have a random version byte /
  checksum some of the time.

The GameClass image is random bytes (member names NUL-terminated inside their 0x30 bytes, the
map-name table count zeroed); the ability table GameClass+0x34410 points to is synthetic.
libc ``strlen`` / ``memcpy`` / ``__strcpy_chk`` and ``_MALLOC`` are implemented; ``gmtime``
returns a synthetic ``struct tm``.  No game data.

    python tools/save_oracle.py diff [--n N] [--seed S] [--family set,get]
    python tools/save_oracle.py export-vectors --seed 20261010 --n 6 \
           --out tests/fixtures/save_record_vectors.json
    python tools/save_oracle.py retail PATH/save.bin [--arm]   # check the user's own file (prints only)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from arm_harness import ArmHarness, DEFAULT_SO  # noqa: E402
from ffd.formats import android_save as AS  # noqa: E402

GC_SIZE = 0x4e000
SET_SYM = '_ZN9GameClass11SetGameDataEPc'
GET_SYM = '_ZN9GameClass11GetGameDataEPc'
NATIVE = ('GameClass11SetGameData', 'GameClass13SetMemberData', 'FieldClass8SaveData',
          'FieldClass11GetFlagSize', 'FieldClass12GetFlagValue', 'FieldClass15GetVariableSize',
          'FieldClass20GetReferenceVariable', 'FieldClass11GetVariableEii', 'SetLongToBuff',
          'GetBuffToLong', 'FieldClass12SetFlagValue', 'FieldClass11SetVariableEiii',
          'FieldClass8LoadData', 'GameClass11GetGameData', 'GameClass14ReadMemberData',
          '_Z8MATH_MINii', '_Z8MATH_MAXii')
HOOKS = {'GameClass12SetJobStatus': ('GameClass::SetJobStatus', 2),
         'GameClass21InitMemberAbilitySlot': ('GameClass::InitMemberAbilitySlot', 2),
         'GameClass17LoadStoryGameData': ('GameClass::LoadStoryGameData', None),
         'SoundCtrlClass12SetBGMVolume': ('SoundCtrlClass::SetBGMVolume', 1),
         'SoundCtrlClass11SetSEVolume': ('SoundCtrlClass::SetSEVolume', 1),
         '_Z12SetFixScreenb': ('SetFixScreen', 0),
         'GameClass8_sprintf': ('GameClass::_sprintf', None),
         '_Z7_MALLOCi': ('_MALLOC', 0)}


def _hook_list(calls):
    out = []
    for name, args in calls:
        for key, (label, argi) in HOOKS.items():
            if key in name:
                if argi is None:
                    out.append((label,))
                else:
                    v = args[argi] & (0xFF if label in ('GameClass::SetJobStatus',
                                                        'GameClass::InitMemberAbilitySlot',
                                                        'SetFixScreen') else 0xFFFFFFFF)
                    out.append((label, v))
                break
    return out


class Oracle(ArmHarness):
    def __init__(self, so_path=DEFAULT_SO):
        super().__init__(so_path, native=NATIVE)
        self.retval['strlen'] = self._strlen
        self.retval['memcpy'] = self._memcpy
        self.retval['__strcpy_chk'] = self._strcpy
        self.retval['_Z7_MALLOCi'] = lambda a: self.alloc(max(16, (a[0] & 0xffffffff) + 16), 16)
        self.retval['time'] = lambda a: 0x6700_0000
        self.retval['gmtime'] = lambda a: self.tm_ptr

    def _strlen(self, a):
        p, n = a[0], 0
        while self.r8(p + n):
            n += 1
        return n

    def _memcpy(self, a):
        if a[2]:
            self.write(a[0], self.read(a[1], a[2] & 0xffffffff))
        return a[0]

    def _strcpy(self, a):
        n = self._strlen([a[1]])
        self.write(a[0], self.read(a[1], n + 1))
        return a[0]

    def setup(self, gc_img, buf, now=None, abil=None):
        self.clear_heap()
        self.gc = self.alloc(GC_SIZE, 0x1000)
        self.buf = self.alloc(AS.SUSPEND_SIZE)
        self.tm_ptr = self.alloc(64)
        self.set_applet(self.gc)
        if abil is not None:
            tab = self.alloc(256 * 0x30)
            for aid, sz in abil.items():
                self.w8(tab + aid * 0x30 + 0x10, sz)
            struct.pack_into('<Q', gc_img, AS.ABILITY_TABLE, tab)
        self.write(self.gc, gc_img)
        self.write(self.buf, buf)
        if now is not None:
            year, mon, mday, hour, mi, sec = now
            self.write(self.tm_ptr, struct.pack('<9i', sec, mi, hour, mday, mon, year, 0, 0, 0))


# --------------------------------------------------------------------- generators ----


def rand_image(rng):
    gc = bytearray(rng.randbytes(GC_SIZE))
    for i in range(AS.MEMBERS):
        m = AS.MEMBER_BASE + i * AS.MEMBER_SIZE
        n = rng.choice([0, 1, 5, 12, 0x2f, rng.randrange(0x30)])
        for k in range(n):
            if gc[m + k] == 0:
                gc[m + k] = 0x41
        gc[m + n] = 0
        gc[m + 0x30] = rng.choice([i, rng.randrange(8), rng.randrange(8, 24), rng.randrange(256)])
        struct.pack_into('<h', gc, m + 0x302, rng.choice([6, 6, 6, rng.randrange(-2, 9)]))
        for k in range(12):
            struct.pack_into('<h', gc, m + 0x304 + 2 * k,
                             rng.choice([0, 0, rng.randrange(1, 256), -rng.randrange(1, 4),
                                         rng.randrange(-0x8000, 0x8000)]))
    for o, v in ((AS.FC + AS.PAGE_REG, rng.randrange(6)), (AS.FC + AS.PAGE_DEFAULT, rng.randrange(6)),
                 (0x1a030, 0)):
        struct.pack_into('<i', gc, o, v)
    if rng.random() < 0.5:
        struct.pack_into('<I', gc, 0x19fe8, struct.unpack_from('<I', gc, AS.FC + 0xe464)[0])
    return gc


def rand_record(rng, img_from=None):
    buf = bytearray(rng.randbytes(AS.SUSPEND_SIZE))
    for i in range(AS.MEMBERS):
        o = i * AS.MEMBER_REC
        buf[o + 0x1761] = rng.choice([0, 3, 0x2f, rng.randrange(0x30)])
    if rng.random() < 0.3:
        for b in range(AS.BAGS):              # a plausible count table (−1 = not held)
            for k in range(0, AS.BAG_SLOTS, rng.randrange(1, 9)):
                struct.pack_into('>h', buf, 0x2a1 + 0x780 * b + 2 * k, rng.choice([-1, 0, 5, 99]))
    for o in (0x13, 0x14, 0x16a1, 0x20):
        buf[o] = rng.choice([0, 1, 2, buf[o]])
    buf[0x3ada] = rng.choice([1, 1, 0, buf[0x3ada]])
    buf[0] = AS.VERSION if rng.random() < 0.9 else rng.randrange(256)
    buf[AS.CHECKSUM] = AS.checksum(buf) if rng.random() < 0.85 else rng.randrange(256)
    return buf


def rand_abil(rng):
    return {a: rng.choice([0, 1, 1, 1, 2, 2, 3, rng.randrange(8)]) for a in range(1, 256)}


# --------------------------------------------------------------------------- runs ----


def run_set(o, gc_img, buf, now):
    o.setup(gc_img, buf, now)
    o.call(SET_SYM, o.gc, o.buf)
    return o.read(o.buf, AS.SUSPEND_SIZE), o.read(o.gc, GC_SIZE)


def model_set(gc_img, buf, now):
    gc, b = bytearray(gc_img), bytearray(buf)
    AS.set_game_data(gc, b, now)
    return bytes(b), bytes(gc)


def run_get(o, gc_img, buf, abil):
    img = bytearray(gc_img)
    o.setup(img, buf, abil=abil)
    ret = o.call(GET_SYM, o.gc, o.buf) & 1
    return ret, o.read(o.gc, GC_SIZE), _hook_list(o.calls), o.gc, bytes(img)


def model_get(img, buf, abil, gc_addr):
    gc = bytearray(img)
    hooks = []
    ret = AS.get_game_data(gc, bytearray(buf), gc_addr, lambda a: abil.get(a, 0), hooks)
    return ret, bytes(gc), hooks


def _first_diff(a, b, what):
    for i in range(min(len(a), len(b))):
        if a[i] != b[i]:
            return f'{what} +{i:#x}: arm {a[i]:#04x} model {b[i]:#04x}'
    return None


def diff(n, seed, families):
    o = Oracle()
    rng = random.Random(seed)
    bad = 0
    stats = {f: 0 for f in families}
    cov = {'loaded': 0, 'rejected': 0, 'story_reload': 0, 'volumes': 0}
    for case in range(n):
        for fam in families:
            if fam == 'set':
                img = rand_image(rng)
                buf = bytearray(rng.randbytes(AS.SUSPEND_SIZE))
                now = tuple(rng.randrange(-5, 300) for _ in range(6))
                a = run_set(o, img, buf, now)
                m = model_set(img, buf, now)
                err = _first_diff(a[0], m[0], 'record') or _first_diff(a[1], m[1], 'gameclass')
            else:
                img = rand_image(rng)
                buf = rand_record(rng)
                if rng.random() < 0.4:            # the saved scenario = the loaded story bank
                    struct.pack_into('<i', img, 0x19fe8, AS._s8(buf[0x13]))
                abil = rand_abil(rng)
                ret, gca, hooks, gc_addr, img2 = run_get(o, img, buf, abil)
                mret, gcm, mhooks = model_get(img2, buf, abil, gc_addr)
                err = None
                if ret != mret:
                    err = f'ret arm {ret} model {mret}'
                err = err or _first_diff(gca, gcm, 'gameclass')
                if not err and hooks != mhooks:
                    err = f'hooks arm {hooks[:8]}… model {mhooks[:8]}…'
                cov['loaded' if ret else 'rejected'] += 1
                cov['story_reload'] += any(h[0] == 'GameClass::LoadStoryGameData' for h in hooks)
                cov['volumes'] += any(h[0] == 'SoundCtrlClass::SetBGMVolume' for h in hooks)
            stats[fam] += 1
            if err:
                bad += 1
                if bad <= 10:
                    print(f'MISMATCH {fam} case {case}: {err}')
    print(f'{sum(stats.values())} cases {stats}, {bad} mismatches; get coverage {cov}')
    return bad


# ------------------------------------------------------------------------ vectors ----


def _runs(b, base=None):
    """Nonzero byte runs of b (or bytes differing from base) as [[offset, hex], …]."""
    out, i, n = [], 0, len(b)
    ref = base if base is not None else bytes(n)
    while i < n:
        if b[i] != ref[i]:
            j = i
            while j < n and (b[j] != ref[j] or (j + 1 < n and b[j + 1] != ref[j + 1])):
                j += 1
            out.append([i, bytes(b[i:j]).hex()])
            i = j
        else:
            i += 1
    return out


def sparse_image(rng):
    """A zero GameClass image with a few hundred random fields set (portable vectors)."""
    gc = bytearray(GC_SIZE)
    regions = [(0x1a130, 8), (0x21488, 12), (0x19fe0, 12), (0x1a138, 0x48), (0x42d28, 4),
               (0x35bb8, 4), (0x21730, 4), (0x21424, 0x104), (0x2172c, 3), (0x4deb4, 20),
               (0x35684, 2), (0x42ce0, 2), (0x35d40, 0x14), (0x25348, 0x10), (0x35ba0, 4),
               (AS.FC, 8), (AS.FC + 0xe488, 0xd24)]
    for off, size in regions:
        for _ in range(max(1, size // 24)):
            k = off + rng.randrange(size)
            gc[k] = rng.randrange(256)
    for b in range(AS.BAGS):
        for _ in range(12):
            i = rng.randrange(AS.BAG_SLOTS)
            gc[AS.BAG_IDS + b * AS.BAG_STRIDE + 4 * i] = rng.randrange(1, 256)
            struct.pack_into('<h', gc, AS.BAG_COUNTS + b * AS.BAG_STRIDE + 4 * i,
                             rng.choice([-1, 1, 7, 99]))
    for i in range(AS.MEMBERS):
        m = AS.MEMBER_BASE + i * AS.MEMBER_SIZE
        name = bytes(rng.randrange(0x41, 0x5b) for _ in range(rng.randrange(0, 9)))
        gc[m:m + len(name)] = name
        gc[m + 0x30] = i
        for f in (0x34, 0x58, 0xc0):
            gc[m + f] = rng.randrange(256)
        for f in (0x38, 0x118, 0x11c, 0x120, 0x3c, 0x4e, 0x1f0, 0x1f4):
            struct.pack_into('<H', gc, m + f, rng.randrange(0x10000))
        for k in range(6):
            struct.pack_into('<h', gc, m + 0x304 + 2 * k, rng.choice([0, rng.randrange(1, 256), -1]))
        struct.pack_into('<h', gc, m + 0x302, 6)
        for f in range(0x5c, 0x114, 7):
            gc[m + f] = rng.randrange(256)
    for o, v in ((AS.FC + AS.PAGE_REG, rng.randrange(6)), (AS.FC + AS.PAGE_DEFAULT, rng.randrange(6))):
        struct.pack_into('<i', gc, o, v)
    return gc


def export_vectors(n, seed, out):
    o = Oracle()
    rng = random.Random(seed)
    vecs = []
    for case in range(n):
        img = sparse_image(rng)
        now = (126 + rng.randrange(3), rng.randrange(12), rng.randrange(1, 29), rng.randrange(24),
               rng.randrange(60), rng.randrange(60))
        rec, gca = run_set(o, img, bytes(AS.SUSPEND_SIZE), now)
        rec = rec[:AS.SAVE_SIZE]
        m = model_set(img, bytes(AS.SUSPEND_SIZE), now)
        assert m[0][:AS.SAVE_SIZE] == rec and m[1] == gca, 'model disagrees with ARM'
        vecs.append({'family': 'set', 'gameclass': _runs(img), 'now': list(now),
                     'record': _runs(rec), 'record_sha256': hashlib.sha256(rec).hexdigest(),
                     'gameclass_after': _runs(gca, img)})
        # read it back into a fresh zero image (with a small ability table)
        abil = {a: rng.choice([0, 1, 2]) for a in range(1, 256)}
        zero = bytearray(GC_SIZE)
        for i in range(AS.MEMBERS):
            zero[AS.MEMBER_BASE + i * AS.MEMBER_SIZE + 0x30] = i
            struct.pack_into('<h', zero, AS.MEMBER_BASE + i * AS.MEMBER_SIZE + 0x302, 6)
            struct.pack_into('<i', zero, AS.MEMBER_BASE + i * AS.MEMBER_SIZE + 0x1f0, 9999)
            struct.pack_into('<i', zero, AS.MEMBER_BASE + i * AS.MEMBER_SIZE + 0x1f4, 999)
        rbuf = bytearray(AS.SUSPEND_SIZE)
        rbuf[:AS.SAVE_SIZE] = rec
        if case % 4 == 3:
            rbuf[0x40] ^= 1                                   # a bad checksum: rejected
        ret, gcb, hooks, gc_addr, img2 = run_get(o, zero, rbuf, abil)
        mret, gcm, mh = model_get(img2, rbuf, abil, gc_addr)
        assert (ret, gcb, hooks) == (mret, gcm, mh), 'model disagrees with ARM (get)'
        after = bytearray(gcb)
        for p in (0x25338, 0x25340):          # absolute pointers → relative to the GameClass
            v = struct.unpack_from('<Q', after, p)[0]
            if v:
                struct.pack_into('<Q', after, p, v - gc_addr)
        base = bytearray(img2)
        struct.pack_into('<Q', base, AS.ABILITY_TABLE, 0)
        struct.pack_into('<Q', after, AS.ABILITY_TABLE, 0)
        vecs.append({'family': 'get', 'gameclass': _runs(base),
                     'record_from': len(vecs) - 1, 'record_xor': [[0x40, 1]] if case % 4 == 3 else [],
                     'ability_size': {str(a): s for a, s in abil.items() if s},
                     'ret': ret, 'hooks': [list(h) for h in hooks],
                     'gameclass_after': _runs(after, base)})
    doc = {'schema': 'fforacle.save.record/1',
           'source': 'tools/save_oracle.py export-vectors (ARM libjniproxy.so, synthetic state)',
           'seed': seed, 'gameclass_size': GC_SIZE, 'record_size': AS.SAVE_SIZE,
           'notes': 'byte runs are [offset, hex]; gameclass offsets are GameClass-relative; '
                    'get: the record is vector[record_from].record with record_xor applied; '
                    'the two bag pointers GameClass+0x25338/+0x25340 are stored relative '
                    'to the GameClass; the ability table pointer +0x34410 is zeroed.',
           'vectors': vecs}
    with open(out, 'w') as fh:
        json.dump(doc, fh, separators=(',', ':'))
        fh.write('\n')
    print(f'wrote {len(vecs)} vectors to {out} ({os.path.getsize(out)} bytes)')


def _retail_image():
    img = bytearray(GC_SIZE)
    for i in range(AS.MEMBERS):
        m = AS.MEMBER_BASE + i * AS.MEMBER_SIZE
        img[m + 0x30] = i
        struct.pack_into('<h', img, m + 0x302, 6)
        struct.pack_into('<ii', img, m + 0x1f0, 0x7fffffff, 0x7fffffff)
    return img


def retail(path, arm=False):
    """Check the user's own save.bin (prints only; nothing is written): the header, every
    slot's version / checksum, and for each valid slot a load → re-save round trip through the
    model (and, with ``arm``, through the original)."""
    with open(path, 'rb') as fh:
        data = fh.read()
    print(f'{path}: {len(data)} bytes, header magic {data[:4]!r} '
          f'({"ok" if data[:4] == AS.HEADER_MAGIC else "BAD"}), header byte 5 = {data[5]}, '
          f'last slot byte 0xd = {data[0xd]}')
    o = Oracle() if arm else None
    for slot in range(16):
        off = AS.slot_offset(slot)
        rec = data[off:off + AS.SAVE_SIZE]
        if len(rec) < AS.SAVE_SIZE:
            break
        ok = rec[0] == AS.VERSION and rec[AS.CHECKSUM] == AS.checksum(rec)
        line = f'slot {slot:2}: version {rec[0]} checksum {"ok" if ok else "BAD"}'
        if ok:
            now = tuple(rec[0x3ae0:0x3ae6])
            gc = _retail_image()
            AS.get_game_data(gc, bytearray(rec), 0, lambda a: 1)
            again = bytearray(AS.SAVE_SIZE)
            AS.set_game_data(gc, again, now)
            nd = sum(1 for i in range(AS.SAVE_SIZE) if again[i] != rec[i])
            line += (f"  play {struct.unpack_from('>i', rec, 3)[0]} (x1000 ticks); "
                     f'model load+re-save: {nd} differing bytes')
            if arm:
                buf = bytearray(AS.SUSPEND_SIZE)
                buf[:AS.SAVE_SIZE] = rec
                ret, gca, hooks, gc_addr, img2 = run_get(o, _retail_image(), buf, {a: 1 for a in range(1, 256)})
                mret, gcm, mh = model_get(img2, buf, {a: 1 for a in range(1, 256)}, gc_addr)
                arec, _ = run_set(o, bytearray(gca), bytes(AS.SUSPEND_SIZE), now)
                line += (f"; ARM load {'=' if (ret, gca, hooks) == (mret, gcm, mh) else '≠'} model, "
                         f'ARM re-save differs in {sum(1 for i in range(AS.SAVE_SIZE) if arec[i] != rec[i])} bytes')
        print(line)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    d = sub.add_parser('diff')
    d.add_argument('--n', type=int, default=40)
    d.add_argument('--seed', type=int, default=1)
    d.add_argument('--family', default='set,get')
    e = sub.add_parser('export-vectors')
    e.add_argument('--n', type=int, default=6)
    e.add_argument('--seed', type=int, default=20261010)
    e.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                 'save_record_vectors.json'))
    r = sub.add_parser('retail')
    r.add_argument('path')
    r.add_argument('--arm', action='store_true', help='also run the original under emulation')
    a = ap.parse_args(argv)
    if a.cmd == 'diff':
        return 1 if diff(a.n, a.seed, a.family.split(',')) else 0
    if a.cmd == 'export-vectors':
        export_vectors(a.n, a.seed, a.out)
        return 0
    retail(a.path, a.arm)
    return 0


if __name__ == '__main__':
    sys.exit(main())
