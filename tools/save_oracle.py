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
  checksum some of the time;
* ``resume`` — ``FieldClass::SaveResumeData`` / ``LoadResumeData`` (the 64 field charas, their
  command lists, one byte) at random offsets;
* ``suspend`` — ``GameClass::SaveSuspendData`` / ``LoadSuspendData`` end to end
  (``bytearray::new_byte`` / ``saveData`` / ``loadSaveFile`` implemented over a synthetic
  260 000-byte file): the record handed to ``saveData``, its file offset, the GameClass image;
* ``slotinfo`` — ``GameClass::LoadSaveSlotInfo(slot, record)`` (the load / save menu's slot
  summaries and member copies; ``ReadMemberData`` native) on a 0x75000-byte GameClass image.

The GameClass image is random bytes (member names NUL-terminated inside their 0x30 bytes, the
map-name table count zeroed); the ability table GameClass+0x34410 points to is synthetic.
libc ``strlen`` / ``memcpy`` / ``__strcpy_chk`` and ``_MALLOC`` are implemented; ``gmtime``
returns a synthetic ``struct tm``.  No game data.

    python tools/save_oracle.py diff [--n N] [--seed S] [--family set,get]
    python tools/save_oracle.py export-vectors --seed 20261010 --n 6        # save_record_vectors.json
    python tools/save_oracle.py export-vectors --kind suspend --seed 20261011 --n 4
    python tools/save_oracle.py export-vectors --kind slotinfo --seed 20261012 --n 10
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
SLOT_GC_SIZE = 0x75000          # the slot summaries reach GameClass+0x74784
SLOT_SYM = '_ZN9GameClass16LoadSaveSlotInfoEiPc'
SET_SYM = '_ZN9GameClass11SetGameDataEPc'
GET_SYM = '_ZN9GameClass11GetGameDataEPc'
NATIVE = ('GameClass11SetGameData', 'GameClass13SetMemberData', 'FieldClass8SaveData',
          'FieldClass11GetFlagSize', 'FieldClass12GetFlagValue', 'FieldClass15GetVariableSize',
          'FieldClass20GetReferenceVariable', 'FieldClass11GetVariableEii', 'SetLongToBuff',
          'GetBuffToLong', 'FieldClass12SetFlagValue', 'FieldClass11SetVariableEiii',
          'FieldClass8LoadData', 'GameClass11GetGameData', 'GameClass14ReadMemberData',
          '_Z8MATH_MINii', '_Z8MATH_MAXii', 'FieldClass14SaveResumeData',
          'FieldClass14LoadResumeData', 'SetWordToBuff', 'GetBuffToWord',
          'GameClass15SaveSuspendData', 'GameClass15LoadSuspendData', 'GameClass16LoadSaveSlotInfoEiPc')
SAVE_RESUME = '_ZN10FieldClass14SaveResumeDataEPci'
LOAD_RESUME = '_ZN10FieldClass14LoadResumeDataEPci'
SAVE_SUSPEND = '_ZN9GameClass15SaveSuspendDataEv'
LOAD_SUSPEND = '_ZN9GameClass15LoadSuspendDataEv'
SUSPEND_AT = AS.slot_offset(AS.SUSPEND_SLOT)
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
        self.retval['_ZN9bytearray8new_byteEi'] = self._new_byte
        self.retval['_ZN9bytearray4freeEv'] = 0
        self.retval['_ZN9GameClass8saveDataEPKciPvi'] = self._save_data
        self.retval['_Z12loadSaveFilePKc'] = lambda a: self.file
        self.saved = []

    def _new_byte(self, a):
        n = a[1] & 0xffffffff
        p = self.alloc(n + 16)
        self.w64(a[0], p)
        self.w32(a[0] + 8, n)
        return a[0]

    def _save_data(self, a):
        self.saved.append((a[2] & 0xffffffff, self.read(a[3], a[4] & 0xffffffff)))
        return 1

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

    def setup(self, gc_img, buf, now=None, abil=None, story=None):
        self.clear_heap()
        self.gc = self.alloc(len(gc_img), 0x1000)
        self.buf = self.alloc(AS.SUSPEND_SIZE)
        self.tm_ptr = self.alloc(64)
        self.file = 0
        self.saved = []
        self.set_applet(self.gc)
        if abil is not None:
            tab = self.alloc(256 * 0x30)
            for aid, sz in abil.items():
                self.w8(tab + aid * 0x30 + 0x10, sz)
            struct.pack_into('<Q', gc_img, AS.ABILITY_TABLE, tab)
        if story is not None:
            tab = self.alloc(4 * max(1, len(story)))
            for i, v in enumerate(story):
                self.w32(tab + 4 * i, v)
            struct.pack_into('<Q', gc_img, AS.STORY_BANK_FLAGS, tab)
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
    for i in range(AS.CHARAS):
        struct.pack_into('<i', gc, AS.FC + AS.CHARA_BASE + AS.CHARA_SIZE * i + 4 * AS.CHARA_CMD_WORD,
                         rng.choice([i, rng.randrange(64), rng.randrange(-4, 140)]))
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


def run_resume(o, gc_img, buf, off, load):
    o.setup(gc_img, buf)
    o.call(LOAD_RESUME if load else SAVE_RESUME, o.gc + AS.FC, o.buf, off)
    return o.read(o.buf, AS.SUSPEND_SIZE), o.read(o.gc, GC_SIZE)


def model_resume(gc_img, buf, off, load):
    gc, b = bytearray(gc_img), bytearray(buf)
    (AS.load_resume_data if load else AS.save_resume_data)(gc, b, off)
    return bytes(b), bytes(gc)


def run_save_suspend(o, gc_img, now):
    o.setup(gc_img, b'', now)
    ret = o.call(SAVE_SUSPEND, o.gc) & 1
    return ret, o.saved, o.read(o.gc, GC_SIZE)


def model_save_suspend(gc_img, now):
    gc, b = bytearray(gc_img), bytearray(AS.SUSPEND_SIZE)
    AS.set_suspend_data(gc, b, now)
    return 1, [(SUSPEND_AT, bytes(b))], bytes(gc)


def run_load_suspend(o, gc_img, rec, abil):
    img = bytearray(gc_img)
    o.setup(img, b'', abil=abil)
    o.file = o.alloc(AS.FILE_SIZE)
    o.write(o.file + SUSPEND_AT, rec)
    o.call(LOAD_SUSPEND, o.gc)
    return o.read(o.gc, GC_SIZE), _hook_list(o.calls), o.gc, bytes(img)


def model_load_suspend(img, rec, abil, gc_addr):
    gc, hooks = bytearray(img), []
    AS.get_suspend_data(gc, bytearray(rec), gc_addr, lambda a: abil.get(a, 0), hooks)
    return bytes(gc), hooks


def rand_slot_record(rng):
    rec = rand_record(rng)
    rec[0] = rng.choice([0, 3, 3, 3, 3, rng.randrange(256)])
    rec[0x20] = rng.choice([0, 1, 2, rng.randrange(0, 120)])        # a signed index: keep >= 0
    rec[0x16a1] = rng.choice([0, 1, 2, rng.randrange(0, 120)])
    side = AS._s8(rec[0x16a1])
    for j in range(8):
        rec[0x16a2 + 8 * side + j] = rng.choice([0xff, 0xff, rng.randrange(24), rng.randrange(8)])
    return rec


def run_slot(o, gc_img, slot, rec, abil, story):
    img = bytearray(gc_img)
    o.setup(img, rec if rec is not None else b'', abil=abil, story=story)
    ret = o.call(SLOT_SYM, o.gc, slot, o.buf if rec is not None else 0) & 1
    return ret, o.read(o.gc, len(img)), _hook_list(o.calls), bytes(img)


def model_slot(img, slot, rec, abil, story):
    gc, hooks = bytearray(img), []
    ret = AS.load_save_slot_info(gc, slot, None if rec is None else bytearray(rec),
                                 lambda i: story[i] if 0 <= i < len(story) else 0,
                                 lambda a: abil.get(a, 0), hooks)
    return ret, bytes(gc), hooks


def rand_suspend(rng):
    rec = rand_record(rng)
    for i in range(AS.CHARAS):
        rec[AS.SAVE_SIZE + i * AS.RESUME_CHARA_BYTES + AS.RESUME_CMD_BYTE] = rng.choice([i, rng.randrange(256)])
    if rec[0] == AS.VERSION and rng.random() < 0.85:
        rec[AS.CHECKSUM] = AS.checksum(rec)
    return rec


def diff(n, seed, families):
    o = Oracle()
    rng = random.Random(seed)
    bad = 0
    stats = {f: 0 for f in families}
    cov = {'loaded': 0, 'rejected': 0, 'story_reload': 0, 'volumes': 0}
    for case in range(n):
        for fam in families:
            if fam == 'slotinfo':
                img = rand_image(rng) + bytearray(rng.randbytes(SLOT_GC_SIZE - GC_SIZE))
                struct.pack_into('<i', img, AS.STORY_BANK_COUNT, rng.choice([16, 16, rng.randrange(-2, 20)]))
                n = max(0, AS._s32(img, AS.STORY_BANK_COUNT))
                story = [rng.choice([0, 0x10, rng.randrange(1 << 32)]) for _ in range(n)]
                rec = None if rng.random() < 0.05 else rand_slot_record(rng)
                abil = rand_abil(rng)
                slot = rng.randrange(16)
                ret, gca, hooks, img2 = run_slot(o, img, slot, rec, abil, story)
                mret, gcm, mh = model_slot(img2, slot, rec, abil, story)
                err = None if ret == mret else f'ret arm {ret} model {mret}'
                err = err or _first_diff(gca, gcm, 'gameclass')
                if not err and hooks != mh:
                    err = f'hooks arm {hooks[:6]} model {mh[:6]}'
                kind = 'none' if rec is None else ('empty' if rec[0] == 0 else
                                                   ('summary' if rec[0] == 3 else 'refused'))
                cov['slot_' + kind] = cov.get('slot_' + kind, 0) + 1
                cov['slot_members'] = cov.get('slot_members', 0) + \
                    sum(1 for h in hooks if h[0] == 'GameClass::InitMemberAbilitySlot')
            elif fam == 'resume':
                img = rand_image(rng)
                load = rng.random() < 0.5
                buf = rand_suspend(rng) if load else bytearray(rng.randbytes(AS.SUSPEND_SIZE))
                off = AS.SAVE_SIZE if rng.random() < 0.8 else rng.randrange(0, AS.SAVE_SIZE)
                if load and off != AS.SAVE_SIZE:
                    for i in range(AS.CHARAS):
                        buf[off + i * AS.RESUME_CHARA_BYTES + AS.RESUME_CMD_BYTE] = rng.randrange(64)
                a = run_resume(o, img, buf, off, load)
                m = model_resume(img, buf, off, load)
                err = _first_diff(a[0], m[0], 'buffer') or _first_diff(a[1], m[1], 'gameclass')
            elif fam == 'suspend':
                img = rand_image(rng)
                now = tuple(rng.randrange(0, 200) for _ in range(6))
                a = run_save_suspend(o, img, now)
                m = model_save_suspend(img, now)
                err = None
                if a[0] != m[0] or [x[0] for x in a[1]] != [x[0] for x in m[1]]:
                    err = f'ret / file offsets arm {a[0]} {[x[0] for x in a[1]]} model {m[0]} {[x[0] for x in m[1]]}'
                err = err or _first_diff(a[1][0][1], m[1][0][1], 'suspend record') or \
                    _first_diff(a[2], m[2], 'gameclass (save)')
                if not err:
                    img = rand_image(rng)
                    rec = rand_suspend(rng)
                    abil = rand_abil(rng)
                    gca, hooks, gc_addr, img2 = run_load_suspend(o, img, rec, abil)
                    gcm, mh = model_load_suspend(img2, rec, abil, gc_addr)
                    err = _first_diff(gca, gcm, 'gameclass (load)')
                    if not err and hooks != mh:
                        err = f'hooks arm {hooks[:6]} model {mh[:6]}'
                    cov['loaded' if hooks else 'rejected'] += 1
            elif fam == 'set':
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


def sparse_charas(rng, gc):
    """A few field charas with random saved words and command lists (suspend vectors)."""
    for i in range(AS.CHARAS):
        a = AS.FC + AS.CHARA_BASE + AS.CHARA_SIZE * i
        struct.pack_into('<i', gc, a + 4 * AS.CHARA_CMD_WORD, i)
        if rng.random() < 0.3:
            for k, (size, _) in enumerate(AS.RESUME_INFOS):
                if k == AS.CHARA_CMD_WORD or rng.random() < 0.5:
                    continue
                lim = {2: 1 << 32, 1: 1 << 16, 0: 256}[size]
                struct.pack_into('<I', gc, a + 4 * k, rng.randrange(lim) if rng.random() < 0.8
                                 else (1 << 32) - rng.randrange(1, 3))
            cmd = AS.FC + AS.CMD_BASE + AS.CMD_SIZE * i
            for k in range(rng.randrange(0, 12)):
                gc[cmd + 4 * k] = rng.randrange(1, 256)
    gc[AS.FC + AS.RESUME_TAIL_BYTE] = rng.randrange(256)
    return gc


def export_suspend_vectors(n, seed, out):
    o = Oracle()
    rng = random.Random(seed)
    vecs = []
    for case in range(n):
        img = sparse_charas(rng, sparse_image(rng))
        now = (126, rng.randrange(12), rng.randrange(1, 29), rng.randrange(24), rng.randrange(60),
               rng.randrange(60))
        ret, saved, gca = run_save_suspend(o, img, now)
        m = model_save_suspend(img, now)
        assert (ret, saved, gca) == m, 'model disagrees with ARM (SaveSuspendData)'
        rec = saved[0][1]
        vecs.append({'family': 'save_suspend', 'gameclass': _runs(img), 'now': list(now),
                     'file_offset': saved[0][0], 'record': _runs(rec),
                     'record_sha256': hashlib.sha256(rec).hexdigest(),
                     'gameclass_after': _runs(gca, img)})
        zero = bytearray(GC_SIZE)
        for i in range(AS.MEMBERS):
            m_ = AS.MEMBER_BASE + i * AS.MEMBER_SIZE
            zero[m_ + 0x30] = i
            struct.pack_into('<h', zero, m_ + 0x302, 6)
            struct.pack_into('<ii', zero, m_ + 0x1f0, 9999, 999)
        abil = {a: 1 for a in range(1, 256)}
        rbuf = bytearray(rec)
        if case % 3 == 2:
            rbuf[0x40] ^= 1                                   # a bad record checksum: nothing loads
        gcb, hooks, gc_addr, img2 = run_load_suspend(o, zero, rbuf, abil)
        gcm, mh = model_load_suspend(img2, rbuf, abil, gc_addr)
        assert (gcb, hooks) == (gcm, mh), 'model disagrees with ARM (LoadSuspendData)'
        after = bytearray(gcb)
        for p in (0x25338, 0x25340):
            v = struct.unpack_from('<Q', after, p)[0]
            if v:
                struct.pack_into('<Q', after, p, v - gc_addr)
        base = bytearray(img2)
        struct.pack_into('<Q', base, AS.ABILITY_TABLE, 0)
        struct.pack_into('<Q', after, AS.ABILITY_TABLE, 0)
        vecs.append({'family': 'load_suspend', 'gameclass': _runs(base), 'record_from': len(vecs) - 1,
                     'record_xor': [[0x40, 1]] if case % 3 == 2 else [], 'ability_size': 1,
                     'hooks': [list(h) for h in hooks], 'gameclass_after': _runs(after, base)})
    doc = {'schema': 'fforacle.save.suspend/1',
           'source': 'tools/save_oracle.py export-vectors --kind suspend (ARM libjniproxy.so, synthetic state)',
           'seed': seed, 'gameclass_size': GC_SIZE, 'record_size': AS.SUSPEND_SIZE,
           'notes': 'save_suspend: GameClass::SaveSuspendData on the image (the record it hands to '
                    'saveData, at file_offset). load_suspend: GameClass::LoadSuspendData of '
                    'vector[record_from].record (record_xor applied) into the image; every ability '
                    'is one cell; the bag pointers are GameClass-relative, +0x34410 zeroed.',
           'vectors': vecs}
    with open(out, 'w') as fh:
        json.dump(doc, fh, separators=(',', ':'))
        fh.write('\n')
    print(f'wrote {len(vecs)} vectors to {out} ({os.path.getsize(out)} bytes)')


def export_slotinfo_vectors(n, seed, out):
    o = Oracle()
    rng = random.Random(seed)
    vecs = []
    for case in range(n):
        src = sparse_image(rng)
        rec = bytearray(AS.SUSPEND_SIZE)
        AS.set_game_data(bytearray(src), rec, (126, 0, 1, 0, 0, 0))
        rec[0x20] = rng.randrange(3)
        rec[0x16a1] = rng.randrange(3)
        side = rec[0x16a1]
        for j in range(8):
            rec[0x16a2 + 8 * side + j] = rng.choice([0xff, rng.randrange(24)])
        rec[0] = [3, 3, 3, 0, 7][case % 5]
        img = bytearray(SLOT_GC_SIZE)
        for i in range(AS.MEMBERS):
            m = AS.MEMBER_BASE + i * AS.MEMBER_SIZE
            img[m + 0x40:m + 0x4e] = rng.randbytes(14)
            img[m + 0xbc:m + 0xc0] = rng.randbytes(4)
        struct.pack_into('<i', img, AS.STORY_BANK_COUNT, 16)
        story = [rng.choice([0, 0x10, 0x11]) for _ in range(16)]
        slot = rng.randrange(16)
        for j in range(8):
            c = AS.SLOT_MEMBERS + AS.SLOT_MEMBERS_SIZE * slot + AS.MEMBER_SIZE * j
            struct.pack_into('<h', img, c + 0x302, 6)
            struct.pack_into('<ii', img, c + 0x1f0, 9999, 999)
        abil = {a: 1 for a in range(1, 256)}
        ret, gca, hooks, img2 = run_slot(o, img, slot, rec, abil, story)
        mret, gcm, mh = model_slot(img2, slot, rec, abil, story)
        assert (ret, gca, hooks) == (mret, gcm, mh), 'model disagrees with ARM (LoadSaveSlotInfo)'
        base = bytearray(img2)
        after = bytearray(gca)
        for b in (base, after):
            struct.pack_into('<Q', b, AS.ABILITY_TABLE, 0)
            struct.pack_into('<Q', b, AS.STORY_BANK_FLAGS, 0)
        vecs.append({'family': 'slotinfo', 'slot': slot, 'gameclass': _runs(base),
                     'story_flags': story, 'ability_size': 1,
                     'record': _runs(rec[:AS.SAVE_SIZE]), 'ret': ret,
                     'hooks': [list(h) for h in hooks], 'gameclass_after': _runs(after, base)})
    doc = {'schema': 'fforacle.save.slotinfo/1',
           'source': 'tools/save_oracle.py export-vectors --kind slotinfo (ARM libjniproxy.so, synthetic state)',
           'seed': seed, 'gameclass_size': SLOT_GC_SIZE,
           'notes': 'GameClass::LoadSaveSlotInfo(slot, record): story_flags = the words the table '
                    'at GameClass+0x1a108 holds (pointer zeroed, as is +0x34410); every ability '
                    'one cell; expect ret, hooks and every changed GameClass byte.',
           'vectors': vecs}
    with open(out, 'w') as fh:
        json.dump(doc, fh, separators=(',', ':'))
        fh.write('\n')
    print(f'wrote {len(vecs)} vectors to {out} ({os.path.getsize(out)} bytes)')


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
            info = bytearray(SLOT_GC_SIZE)
            struct.pack_into('<i', info, AS.STORY_BANK_COUNT, 16)
            AS.load_save_slot_info(info, slot, bytearray(rec), lambda i: 0, lambda a: 1)
            sb = AS.SLOT_INFO + AS.SLOT_INFO_SIZE * slot
            ids = struct.unpack_from('<8i', info, AS.SLOT_PARTY_IDS + 0x20 * slot)
            line += (f"  [summary: gil {struct.unpack_from('<I', info, sb + 8)[0]}, bank "
                     f"{struct.unpack_from('<i', info, sb + 0x14)[0]}, party {[i for i in ids if i >= 0]}]")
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
    sus = data[SUSPEND_AT:SUSPEND_AT + AS.SUSPEND_SIZE]
    if len(sus) == AS.SUSPEND_SIZE and sus[0] == AS.VERSION and sus[AS.CHECKSUM] == AS.checksum(sus):
        cs = sus[AS.SUSPEND_CHECKSUM] == AS.suspend_checksum(sus)
        gc = _retail_image()
        AS.get_suspend_data(gc, bytearray(sus), 0, lambda a: 1)
        again = bytearray(AS.SUSPEND_SIZE)
        AS.set_suspend_data(gc, again, tuple(sus[0x3ae0:0x3ae6]))
        nd = sum(1 for i in range(AS.SUSPEND_SIZE) if again[i] != sus[i])
        line = (f'suspend: checksum {"ok" if cs else "BAD"}; model load+re-save of all 0x5a9d bytes: '
                f'{nd} differing bytes')
        if arm:
            abil = {a: 1 for a in range(1, 256)}
            gca, hooks, gc_addr, img2 = run_load_suspend(o, _retail_image(), sus, abil)
            gcm, mh = model_load_suspend(img2, sus, abil, gc_addr)
            ret, saved, _ = run_save_suspend(o, bytearray(gca), tuple(sus[0x3ae0:0x3ae6]))
            ad = sum(1 for i in range(AS.SUSPEND_SIZE) if saved[0][1][i] != sus[i])
            line += (f"; ARM load {'=' if (gca, hooks) == (gcm, mh) else '≠'} model, "
                     f'ARM re-save differs in {ad} bytes (written at {saved[0][0]:#x})')
        print(line)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    d = sub.add_parser('diff')
    d.add_argument('--n', type=int, default=40)
    d.add_argument('--seed', type=int, default=1)
    d.add_argument('--family', default='set,get,resume,suspend,slotinfo')
    e = sub.add_parser('export-vectors')
    e.add_argument('--n', type=int, default=6)
    e.add_argument('--seed', type=int, default=20261010)
    e.add_argument('--kind', choices=('record', 'suspend', 'slotinfo'), default='record')
    e.add_argument('--out', default=None)
    r = sub.add_parser('retail')
    r.add_argument('path')
    r.add_argument('--arm', action='store_true', help='also run the original under emulation')
    a = ap.parse_args(argv)
    if a.cmd == 'diff':
        return 1 if diff(a.n, a.seed, a.family.split(',')) else 0
    if a.cmd == 'export-vectors':
        fx = os.path.join(os.path.dirname(HERE), 'tests', 'fixtures')
        if a.kind == 'slotinfo':
            export_slotinfo_vectors(a.n, a.seed, a.out or os.path.join(fx, 'save_slotinfo_vectors.json'))
        elif a.kind == 'suspend':
            export_suspend_vectors(a.n, a.seed, a.out or os.path.join(fx, 'save_suspend_vectors.json'))
        else:
            export_vectors(a.n, a.seed, a.out or os.path.join(fx, 'save_record_vectors.json'))
        return 0
    retail(a.path, a.arm)
    return 0


if __name__ == '__main__':
    sys.exit(main())
