#!/usr/bin/env python3
"""btltext_oracle.py — the Android battle text against the ORIGINAL ARM64 code (Unicorn).

Built on ``tools/menutext_oracle.py`` (the GameClass image, the font, the graphics, the recorded
calls): each case adds a ``BattleClass`` image (``ffd.battle.text.BC``) with 13 actors, their
``MtxObjCtrl``\\ s, the enemy table, menu lists and synthetic effects, runs a program of battle
text routines natively and compares the GL calls, the JNI calls, the font and every byte of the
world with ``ffd.battle.text`` (``ffd.battle.text_vectors``).  Windows, icons, sprites, images and
effects are recorded calls; ``GetUVDataSize`` (icon rects), ``GetTouchInfo`` and ``EffectPlay``
are answered from the case's seeds.  Nothing from the binary is stored.

    python tools/btltext_oracle.py diff --n 100
    python tools/btltext_oracle.py export-vectors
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

import menutext_oracle as MT  # noqa: E402
import text_oracle as TO  # noqa: E402
from arm_harness import DEFAULT_SO, HAVE_DEPS  # noqa: E402
from ffd.battle import text as BT  # noqa: E402
from ffd.battle import text_vectors as BV  # noqa: E402
from ffd.menus import draw as D  # noqa: E402
from ffd.menus import mem as M  # noqa: E402
from ffd.menus import widgets as W  # noqa: E402
from ffd.text import tokens as T  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(HERE), 'tests', 'fixtures', 'battle_text_vectors.json')
B_ = '_ZN11BattleClass'
G3D = 'EP13MtxGraphics3D'
BSYM = {
    'top': B_ + '15StartTopMessageEPKci', 'topicon': B_ + '19StartTopMessageIconEPKcii',
    'topexec': B_ + '14TopMessageExecEv', 'topdraw': B_ + '14TopMessageDraw' + G3D,
    'bottom': B_ + '18StartBottomMessageEPKc', 'bottomend': B_ + '16EndBottomMessageEv',
    'bottomdraw': B_ + '13BottomMsgDraw' + G3D,
    'party': B_ + '21DrawPlayerParamWindow' + G3D, 'target': B_ + '31DrawPlayerParamWindowTargetMode' + G3D,
    'enemy': B_ + '20DrawEnemyParamWindow' + G3D, 'skill': B_ + '19DrawSkillInfoWindow' + G3D,
    'erricon': B_ + '25DrawPlayerErrorStatusIcon' + G3D + 'R6BTLACTii',
    'errmsg': B_ + '25DrawPlayerErrorStatus2Msg' + G3D + 'R6BTLACTii',
    'magicicon': B_ + '25DrawPlayerMagicStatusIcon' + G3D + 'R6BTLACTii',
    'menu': B_ + '14BattleMenuDraw' + G3D, 'mmain': B_ + '18DrawBattleMenuMain' + G3D,
    'mskill': B_ + '19DrawBattleMenuSkill' + G3D, 'mitem': B_ + '18DrawBattleMenuItem' + G3D,
    'mequip': B_ + '25DrawBattleMenuEquipChange' + G3D, 'act': B_ + '17DrawMenuActCursor' + G3D,
    'status': B_ + '14StatusDispDraw' + G3D, 'win': B_ + '20BattleScaduleWinDraw' + G3D,
    'result': B_ + '16BattleResultDraw' + G3D, 'damage': B_ + '13PlayDamageEfcER6BTLACTb',
    'miss': B_ + '11PlayMissEfcER6BTLACT',
}
BNATIVE = tuple(BSYM.values()) + (
    B_ + '14CalcEnemyGroupEv', B_ + '18CheckEnemyPositionEv', '_ZN9GameClass12GetEnemyDataEi',
    '_ZN9GameClass11GetIconRectEiRiS0_S0_S0_', '_ZN9GameClass16DrawBtlIconAnimeEP13MtxGraphics3Diiffii',
    '_ZN9GameClass18DrawBtlStatusAnimeEP13MtxGraphics3Diiffii', '_ZN10MtxAnmCtrl12SetImageListEiP10MtxTexture',
    '_ZN9GameClass21GetCommandAbilityDataEi', '_ZN9GameClass15DrawValueStringEiiii',
    '_ZN9GameClass19DrawStringMultiLineEP13MtxGraphics3DPKciiii', '_ZN9GameClass16CalcStrLineCountER7MtxFontPKci',
    '_ZN9GameClass21CreateStrParseMessageER7MtxFontPKciPS3_')
STUB_EFFECT = B_ + '10EffectPlayEiiP10MtxObjCtrlS1_iii'
STUB_TOUCH = '_Z12GetTouchInfov'
STUB_SE = '_ZN14SoundCtrlClass9ReserveSEEi'
REC_IMAGEEX = '_ZN13MtxGraphics3D11DrawImageExER10MtxTextureffffffffiii'
TOUCH = M.WORLD_BASE + 0x0048_0000                   # the touch info GetTouchInfo returns


def _fix_names(o):
    """Resolve each symbol (a few names are only known by their demangled form)."""
    missing = [n for n in BNATIVE + (STUB_EFFECT, STUB_TOUCH, STUB_SE, REC_IMAGEEX) if n not in o.syms]
    if missing:
        raise SystemExit(f'symbols not in the .so: {missing}')


if HAVE_DEPS:
    from unicorn import UcError

    class BattleTextOracle(MT.MenuTextOracle):
        def __init__(self, so_path=DEFAULT_SO):
            super().__init__(so_path)
            self.native = tuple(self.native) + BNATIVE
            _fix_names(self)

        def is_native(self, name):
            return name not in (STUB_EFFECT, STUB_TOUCH, STUB_SE, REC_IMAGEEX) and super().is_native(name)
else:                                                   # pragma: no cover
    BattleTextOracle = None


# ================================================================== the ARM side ===
def _battle_stubs(o, case):
    syn = case['state'].get('syn', {})
    R = o.retval
    rect = BV.syn_icon_rect(syn.get('icon', 0))

    def uv_size(a):                                    # GetUVDataSize: all four outputs
        i = o.s32(a[1])
        for k, v in zip((2, 3, 4, 5), rect(i)):
            o.w32(a[k], v)
        o.mcalls.append(['GetUVDataSize', i])
        return 0
    R[MT.STUB_UVSIZE] = uv_size
    tsyn = BV.syn_touch(syn.get('touch', 0))

    def touch(a):
        n = sum(1 for c in o.mcalls if c[0] == 'GetTouchInfo')
        o.mcalls.append(['GetTouchInfo'])
        o.w8(TOUCH + 0x10, tsyn(n))
        return TOUCH
    R[STUB_TOUCH] = touch
    R[STUB_SE] = lambda a: o.mcalls.append(['ReserveSE', o.s32(a[1])]) or 0

    def strcpy_chk(a):                                  # (dst, src, dst_len)
        b = MT._cstr(o, a[1])
        if len(b) + 1 > a[2]:
            raise TO._Hang()                            # __strcpy_chk aborts
        o.write(a[0], b + b'\0')
        return a[0]
    R['__strcpy_chk'] = strcpy_chk
    effs = case['state'].get('effects', [])

    def effect(a):
        k = sum(1 for c in o.mcalls if c[0] == 'EffectPlay')
        o.mcalls.append(['EffectPlay', o.s32(a[1]), o.s32(a[2]), a[3], a[4], o.s32(a[5]), o.s32(a[6]),
                         o.s32(a[7])])
        return effs[k] if k < len(effs) else 0
    R[STUB_EFFECT] = effect
    R[REC_IMAGEEX] = lambda a: o.gl.append(['DrawImageEx', a[1]] + [TO.GO._hx(o.sbits(k)) for k in range(8)]
                                           + [o.s32(a[2]), o.s32(a[3]), o.s32(a[4])]) or 0


def battle_op(o, op, g, gc, max_ins):
    done, v = MT._common_op(o, op, g, gc, max_ins)
    if done:
        return v
    k, a = op[0], op[1:]
    bc = BT.BC
    sym = o.syms[BSYM[k]]

    def call(*args):
        return o.call(sym, *args, max_ins=max_ins)
    if k == 'top':
        call(bc, o.put_scratch(bytes.fromhex(a[0])), a[1])
    elif k == 'topicon':
        call(bc, o.put_scratch(bytes.fromhex(a[0])), a[1], a[2])
    elif k in ('topexec', 'bottomend'):
        call(bc)
    elif k == 'bottom':
        call(bc, o.put_scratch(bytes.fromhex(a[0])))
    elif k in ('erricon', 'errmsg', 'magicicon'):
        call(bc, g, BT.BC + BT.ACT0 + BT.ACT_SIZE * a[0], a[1], a[2])
    elif k == 'damage':
        return call(bc, BT.BC + BT.ACT0 + BT.ACT_SIZE * a[0], a[1])
    elif k == 'miss':
        return call(bc, BT.BC + BT.ACT0 + BT.ACT_SIZE * a[0])
    else:
        call(bc, g)
    return None


def arm_battle(o, case):
    def handle(op, g, gc, max_ins):
        return battle_op(o, op, g, gc, max_ins)
    orig = MT._menu_stubs

    def stubs(o_, case_):
        orig(o_, case_)
        _battle_stubs(o_, case_)
    MT._menu_stubs = stubs
    try:
        out = MT._run_ops(o, case, handle)
    finally:
        MT._menu_stubs = orig
    if 'world' in out:
        p = int.from_bytes(bytes(o.uc.mem_read(BT.BC + BT.B_BOTTOM_LINES, 8)), 'little')
        n = int.from_bytes(bytes(o.uc.mem_read(BT.BC + BT.B_BOTTOM_N, 4)), 'little', signed=True)
        lines = None
        if p:
            lines = []
            for k in range(max(n, 0)):
                q = int.from_bytes(bytes(o.uc.mem_read(p + 8 * k, 8)), 'little')
                lines.append(None if q == 0 else MT._cstr(o, q).hex())
        out = BV.mask_bottom(out, lines)
    return out


# ================================================================== worlds ===
_word = MT._word


def add_battle_world(r, mem, pool, members):
    """The BattleClass image, 13 actors, their objects, the enemy table, magic / item texts."""
    gc = M.GC_BASE
    bc = mem.map(BT.BC, BT.BC_SIZE)
    m = mem

    def b32(off, v):
        m.w32(BT.BC + off, v)
    party = r.choice((0, 1, 2, 3, 4, 5, 5, 5))
    for k in range(BT.N_ACT):
        a = BT.BC + BT.ACT0 + BT.ACT_SIZE * k
        on = r.random() < (0.85 if k < 5 else 0.7)
        m.w8(a, 1 if on else 0)
        m.w32(a + 4, k if r.random() < 0.9 else r.randrange(13))
        m.w32(a + BT.A_ID, r.randrange(members) if k < 5 else r.choice((1, 2, 3, 5, 0xdf, r.randrange(0x40))))
        hpmax = r.choice((1, 50, 999, 9999, r.randrange(10000)))
        m.w32(a + BT.A_HPMAX, hpmax)
        m.w32(a + BT.A_HP, r.choice((0, 1, hpmax // 4, hpmax, r.randrange(hpmax + 1))))
        m.w32(a + BT.A_MP, r.choice((0, 9, 99, 999, r.randrange(1000))))
        m.w32(a + BT.A_STATUS, r.choice((0, 0, 0x80000000, 0x40, 0x80, 0xc0, r.getrandbits(32), r.getrandbits(16))))
        m.w32(a + BT.A_STATUS2, r.choice((0, 0, 1, 2, 0x20, 0x40, 0x80, r.getrandbits(16))))
        m.w8(a + 0xba, r.choice((0, 0, 0, 1)))
        m.w8(a + 0xbb, r.choice((0, 0x20, r.getrandbits(8))))
        m.w8(a + 0xbe, r.choice((0, 0, 0x10, 0x20, 0x08, 0x30, r.getrandbits(8))))
        m.w8(a + BT.A_DMG_FLAGS, r.choice((0, 0x10, 0x20, 0x30, r.getrandbits(8))))   # (+0xbe is the ATB mode)
        m.w32(a + BT.A_DMG_HP, r.choice((0, 1, 9, 10, 99, 100, 9999, 12345, -5, -100, r.randint(-99999, 99999))))
        m.w32(a + BT.A_DMG_MP, r.choice((0, 7, 50, -30, r.randint(-999, 999))))
        m.w32(a + BT.A_SPEED, r.choice((0x10, 0x10, 0x11, 0x0f, 0x20, 8, 0x40)))
        for off in (0x140, 0x144, 0x14c):
            m.w32(a + off, r.choice((0x20, 0x20, 0x10, 0x30, 0x1f, 0x21)))
        for off in (0x1b0, 0x1b4, 0x1b8, 0x1bc, 0x1c0, 0x1cc, 0x1e0):
            m.w32(a + off, r.choice((0, 1, 2, 4, 5, 8, -3, r.randrange(20))))
        m.w32(a + 0x1f0, r.choice((0, 1, 9, 10, 15, 99, 100, 123, -4, r.randrange(1000))))
        m.w32(a + 0x220, r.choice((0, 0, 1, 3)))
        m.w32(a + 0x224, r.choice((0, 1, 2, 4, 0x80, 0x100, r.getrandbits(9))))
        m.w32(a + 0x408, r.choice((0, 1, 50, 100, 120, r.randrange(200))))
        m.w32(a + 0x40c, r.choice((0, 100, 100, 1, r.randrange(200))))
        m.w32(a + 0x410, r.choice((0, 30, 100, r.randrange(200))))
        m.w32(a + 0x414, r.choice((0, 100, -1, r.randrange(200))))
        m.w32(a + 0x63c, r.randrange(-40, 500))
        m.w32(a + 0x640, r.randrange(-40, 400))
        m.w32(a + 0x14, r.choice((0, 1, 2)))
        m.w8(a + 0x504, r.choice((0, 0, 1)))
        m.w8(a + 0x505, r.choice((0, 1, 1)))
        m.w8(a + 0x834, r.choice((0, 1, 1)))
        m.w32(a + 0x838, r.choice((-1, 0, 1, 5, r.randrange(40))))
        m.w8(a + 0x83c, r.choice((0, 0, 1)))
        m.w32(a + 0x17c, r.randrange(-5, 50))
        m.w32(a + 0x478, r.randrange(5) if r.random() < 0.95 else r.randrange(-1, 9))
        ob = pool.alloc(0x180)
        m.w8(ob + 0x8e, r.choice((0, 1, 1, 1)))
        for off in (0xb8, 0xbc, 0xc4, 0xc8):
            m.wf32(ob + off, r.choice((0.0, 12.5, -3.25, 300.0, float(r.randrange(-50, 600)), r.uniform(-100, 640))))
        m.wf32(ob + 0xb0, r.choice((16.0, 32.0, 48.5, 64.0, float(r.randrange(1, 200)))))
        m.wf32(ob + 0xb4, r.choice((16.0, 32.0, 40.0, float(r.randrange(1, 200)))))
        m.wf32(ob + 0x68, r.choice((32.0, 64.0, 100.0, float(r.randrange(0, 300)))))
        m.w32(ob + 0x40, r.getrandbits(2))
        m.w8(ob + 0x170, r.choice((0, 0, 1)))
        m.w64(a + BT.A_OBJ, ob)
        if k < 5:
            m.w64(a + 8, gc + T.GC_MEMBERS + m.s32(a + BT.A_ID) * T.MEMBER_SIZE if r.random() < 0.95 else 0)
    b32(BT.B_SPEED, r.choice((16, 16, 8, 24, 32, 1, 0, -16)))
    m.w32(BT.BC + BT.B_FLAGS, r.choice((0, 0, 4, r.getrandbits(8))))
    b32(BT.B_MAGIC_MIN, r.choice((0, 1, 2, 3, 5)))
    m.w8(BT.BC + BT.B_MAGIC_ALL, r.choice((0, 0, 1)))
    m.w8(BT.BC + BT.B_MENU_OPEN, r.choice((0, 1, 1)))
    m.w8(BT.BC + BT.B_MENU_ON, r.choice((0, 1)))
    cur = r.choice((-1, 0, 1, 2, 3, 4))
    m.w64(BT.BC + BT.B_CUR, 0 if cur < 0 else BT.BC + BT.ACT0 + BT.ACT_SIZE * cur)
    b32(BT.B_ICON_ANIM, r.randrange(30))
    b32(0, r.randrange(1000))
    m.w8(BT.BC + BT.B_DIRECT, r.choice((0, 1)))
    # enemy table: GetEnemyData(id) = *(+0x34398) + 0x50·id, +0 the name
    tab = pool.alloc(0x50 * 0x100)
    for k in range(0x100):
        if r.random() < 0.5 or k == 0xdf:
            m.w64(tab + 0x50 * k, pool.cstr(MT._cut_utf8(_word(r), 24)))
        else:
            m.w64(tab + 0x50 * k, pool.cstr(b''))
    m.w64(gc + BT.GC_ENEMIES, tab)
    # magic: name, description, +0x18 kind, +0x19 cost
    mg = m.u64(gc + T.GC_MAGIC)
    for k in range(32):
        m.w64(mg + 0x58 * k + 8, pool.cstr(MT._cut_utf8(_word(r) + b' ' + _word(r), 60)))
        m.w8(mg + 0x58 * k + 0x18, r.choice((0, 1, 2, 2)))
        m.w8(mg + 0x58 * k + 0x19, r.randrange(256))
    for i in range(T.ITEM_COUNT):                       # item descriptions
        p = gc + T.GC_ITEMS + i * T.ITEM_SIZE
        m.w64(p + 8, pool.cstr(MT._cut_utf8(_word(r), 40)) if r.random() < 0.3 else pool.cstr(b''))
    # the controller's battle texture sets
    old = m.u64(gc + D.GC_ANMCTRL)                      # a controller big enough for +0x2f8
    ctrl = pool.alloc(0x400)
    m.write(ctrl, m.read(old, 0x100))
    m.w64(gc + D.GC_ANMCTRL, ctrl)
    m.w64(ctrl + 0x118, pool.alloc(0x40))
    m.w64(ctrl + 0x2f8, pool.alloc(0x40))
    return party


def _base(r, fam):
    st, mem, pool, gc = MT._widget_base(r)               # the menu-text world (font, graphics with
    party = add_battle_world(r, mem, pool, 8)            # the screen origin, layout, MenuClass, items)
    case = {'state': st}
    st['globals'] = {'g_ActivePartyCount': [4, party]}
    st['syn'].update({'touch': r.getrandbits(16)})
    return case, st, mem, pool


#: the ops that only draw: a program draws them again after a font sync, so the text's quads are
#: compared too (a string's glyphs are queued the first frame it is drawn and drawn from the next)
DRAW_OPS = frozenset(('topdraw', 'bottomdraw', 'party', 'target', 'enemy', 'skill', 'menu', 'mmain', 'mskill',
                      'mitem', 'mequip', 'act', 'status', 'win', 'result', 'erricon', 'errmsg', 'magicicon'))


def _redraw(ops):
    return ops + [['sync', 1]] + [list(op) for op in ops if op[0] in DRAW_OPS]


def _finish(case, st, mem, fam, ops):
    st['world'] = M.encode(mem)
    case['case'] = fam
    case['args'] = {'ops': _redraw(ops)}
    return case


def _text(r, n=None):
    s = b' '.join(_word(r) for _ in range(n if n is not None else r.choice((1, 2, 3, 5))))
    return MT._cut_utf8(s, 0xf0)


def gen_bmsg(r):
    case, st, mem, pool = _base(r, 'bmsg')
    ops = []
    for _ in range(r.choice((2, 4, 6))):
        k = r.choice(('top', 'topicon', 'topicon', 'topexec', 'topexec', 'topdraw', 'topdraw', 'bottom', 'bottom',
                      'bottomdraw', 'bottomdraw', 'bottomend', 'w32', 'w32', 'w8'))
        if k == 'w8':
            ops.append(['w8', BT.BC + r.choice((0x7d79, BT.B_BOTTOM_MORE)), r.choice((0, 0, 1))])
            continue
        if k == 'top':
            ops.append([k, _text(r).hex(), r.choice((-3, -2, -1, 0, 1, 2, 16, 30, 100))])
        elif k == 'topicon':
            ops.append([k, _text(r).hex(), r.choice((-2, -2, -1, 0, 5)), r.choice((-1, 0, 1, 0x40, r.randrange(0x100)))])
        elif k == 'bottom':
            ops.append([k, MT._cut_utf8(b'\n'.join(_text(r) for _ in range(r.choice((1, 2, 4, 6)))), 0x1f0).hex()])
        elif k == 'w32':
            off = r.choice((BT.B_TOP_TIME, BT.B_BOTTOM_FIRST, BT.B_BOTTOM_WAIT, BT.B_BOTTOM_BLINK))
            v = r.choice((0, 1, 2, 5, 9)) if off == BT.B_BOTTOM_FIRST else r.choice((-3, -2, -1, 0, 0, 1, 2, 5, 9))
            ops.append(['w32', BT.BC + off, v])    # (a negative first line reads before the heap array)
        else:
            ops.append([k])
        if r.random() < 0.25:
            ops.append(['sync', 1])
    return _finish(case, st, mem, 'bmsg', ops)


def gen_bparam(r):
    case, st, mem, pool = _base(r, 'bparam')
    ops = []
    for _ in range(r.choice((1, 2, 3))):
        k = r.choice(('party', 'party', 'target', 'target', 'enemy', 'enemy', 'skill', 'skill', 'skill', 'erricon', 'errmsg',
                      'magicicon', 'act', 'status'))
        if k in ('erricon', 'errmsg', 'magicicon'):
            ops.append([k, r.randrange(5), r.randrange(-10, 600), r.randrange(-10, 400)])
        else:
            ops.append([k])
    add_skill_state(r, mem, pool)
    return _finish(case, st, mem, 'bparam', ops)


def add_skill_state(r, mem, pool):
    """The menu lists ``DrawSkillInfoWindow`` reads (+0x6e50 / +0x6e68 / +0x6e70)."""
    m = mem
    m.w32(BT.BC + BT.B_MENU_MODE, r.choice((0, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6)))
    lists = pool.alloc(0x120 * 8 + 0x800) if r.random() < 0.85 else 0
    m.w64(BT.BC + BT.B_LISTS, lists)
    if lists:
        for k in range(7):
            blk = lists + 0x120 * k
            m.w32(blk + 0x218, r.choice((-1, 0, 1, 2, 5)))
            items = pool.alloc(0x18 * 8) if r.random() < 0.85 else 0
            m.w64(blk + 0x120 + 200, items)
            for j in range(8 if items else 0):
                m.w32(items + 0x18 * j + 0x10, r.choice((0, -1, 1, 5, 31, r.randrange(0x280))))
            m.w8(blk + 0x120 + 0xb8, r.choice((0, 1)))
            m.w32(blk + 0x120 + 0xbc, r.choice((1, 5, r.randrange(32))))
        m.w32(lists + 0x698, r.choice((-1, 0, 1, 3)))
        it = pool.alloc(0x18 * 8)
        m.w64(lists + 0x5a0 + 200, it)
        for j in range(8):
            m.w32(it + 0x18 * j + 0x10, r.choice((0, 1, 7, r.randrange(0x280))))
    l2 = pool.alloc(0x100)
    m.w32(l2 + 0xb0, r.choice((0, 1, 2, 3, 7)))
    m.w64(BT.BC + BT.B_LIST2, l2)
    menus = pool.alloc(0x400)
    box = pool.alloc(0x40) if r.random() < 0.9 else 0
    m.w64(menus + 0x198, box)
    if box:
        m.w32(box + 8, r.choice((4, 6, 6, 1)))
    m.w64(BT.BC + BT.B_MENUS, menus)
    for k in range(5):                                  # the members' ability rows (+8 → +0x4e shorts)
        a = BT.BC + BT.ACT0 + BT.ACT_SIZE * k
        row = pool.alloc(0x80)
        for j in range(8):
            m.w16(row + 0x4e + 2 * j, r.choice((0, -1, 1, 7, r.randrange(0x280))))
        if m.u64(a + 8) == 0:
            m.w64(a + 8, row)
        else:
            mm = m.u64(a + 8)
            for j in range(8):
                m.w16(mm + 0x4e + 2 * j, r.choice((0, -1, 1, 7, r.randrange(0x280))))


def gen_bmenu(r):
    case, st, mem, pool = _base(r, 'bmenu')
    vt = []
    m = mem
    m.w32(BT.BC + BT.B_MENU_MODE, r.choice((0, 1, 1, 2, 3, 4, 5, 6)))
    m.w32(BT.BC + BT.B_MENU_HIDE, r.choice((0, 0, 1)))
    m.w32(BT.BC + BT.B_CMD_ABIL, r.randrange(32))
    m.w8(BT.BC + BT.B_TARGET_MODE, 0)
    menus = pool.alloc(0x50 * 8 + 0x200)
    m.w64(BT.BC + BT.B_MENUS, menus)
    cur = m.u64(BT.BC + BT.B_CUR)
    if cur == 0:
        m.w64(BT.BC + BT.B_CUR, BT.BC + BT.ACT0)
        cur = BT.BC + BT.ACT0
    m.w32(cur + 0x478, r.randrange(5))
    for off in [0] + [0x50 + 0x50 * k for k in range(5)] + [400]:
        w = menus + off
        n = r.choice((0, 1, 3, 5))
        items = [MT.new_widget_item(r, m, pool, vt, r.choice(('MenuButton', 'JobsMenuButton', 'MenuItem',
                                                                   'JobsMenuListControl')), k, M.GC_BASE)
                 for k in range(n)]
        _link(m, pool, w, items)
    st['vtables'] = vt
    ops = [[r.choice(('menu', 'menu', 'mmain', 'mskill', 'mitem', 'mequip', 'act'))] for _ in range(r.choice((1, 2)))]
    return _finish(case, st, mem, 'bmenu', ops)


def _link(m, pool, widget, items):
    head = 0
    for it in reversed(items):
        node = pool.alloc(0x18)
        m.w64(node, head)
        m.w64(node + 0x10, it)
        head = node
    m.w64(widget + W.W_ITEMS, head)


def gen_bwin(r):
    case, st, mem, pool = _base(r, 'bwin')
    m = mem
    m.w32(BT.BC + BT.B_WIN_STATE, r.choice((0, 1, 2, 3, 4, 4, 0x66, 0x67, 0x68, 300, 5)))
    m.w32(BT.BC + BT.B_STATUS_ON, r.choice((0, 2, 3)))
    m.w32(BT.BC + BT.B_WIN_SLOT, r.randrange(5))
    for off in (BT.B_WIN_EXP, BT.B_WIN_GIL, BT.B_WIN_AP):
        m.w32(BT.BC + off, r.choice((0, 0, 1, 99, 12345, 9999999, -1)))
    for k in range(10):
        m.w32(BT.BC + BT.B_RESULT_ITEMS + 4 * k, r.choice((0, 0, 1, 5, 0x27f, 0x280, -1, r.randrange(0x280))))
        m.w32(BT.BC + BT.B_RESULT_COUNTS + 4 * k, r.choice((0, 1, 2, 99, -1)))
    m.w32(BT.BC + BT.B_FADE, r.choice((0, 0, 1, 0x80, 0xff, -5)))
    ops = [[r.choice(('win', 'win', 'result'))] for _ in range(r.choice((1, 2)))]
    return _finish(case, st, mem, 'bwin', ops)


def gen_bdamage(r):
    case, st, mem, pool = _base(r, 'bdamage')
    m = mem
    effs = []
    for _ in range(6):
        if r.random() < 0.08:
            effs.append(0)
            continue
        e = pool.alloc(0x180)
        n = r.choice((0, 1, 2, 3, 5, 6, 8))
        m.w32(e + 0x54, n)
        kinds = pool.alloc(0x10 * max(n, 1))
        parts = pool.alloc(0x20 * max(n, 1))
        for k in range(n):
            m.w16(kinds + 0x10 * k, r.choice((0, 0, 0, 1)))
            c = pool.alloc(0xc0)
            mode = r.choice((0, 1, 1))
            m.w8(c + 0x20, mode)
            m.w64(c + 0x28, pool.alloc(0x40))
            m.w32(c + 0xb0, r.choice((0, 1, 4)))
            m.w64(parts + 0x20 * k + 8, c)
        m.w64(e + 0x58, kinds)
        m.w64(e + 0x100, parts)
        m.w32(e + 0x2c, r.getrandbits(4))
        for off in (0x140, 0x144, 0x148):
            m.wf32(e + off, r.choice((0.0, 10.0, 200.0, 300.0, float(r.randrange(-50, 400)))))
        effs.append(e)
    st['effects'] = effs
    ops = []
    for _ in range(r.choice((1, 2, 3))):
        if r.random() < 0.75:
            ops.append(['damage', r.randrange(13), r.choice((0, 1))])
        else:
            ops.append(['miss', r.randrange(13)])
    return _finish(case, st, mem, 'bdamage', ops)


def edge_bmsg(r):
    """The bottom message's blinking arrow (wait 0, lines left) and a tap ending a -2 top message."""
    case = gen_bmsg(r)
    st = case['state']
    seed = next(s for s in range(1, 10 ** 6) if BV.syn_touch(s)(0) == 0 and BV.syn_touch(s)(1) == 1)
    st['syn']['touch'] = seed
    ops = [['bottom', MT._cut_utf8(b'\n'.join(_text(r) for _ in range(6)), 0x1f0).hex()],
           ['w32', BT.BC + BT.B_BOTTOM_WAIT, 0], ['bottomdraw'], ['w32', BT.BC + BT.B_BOTTOM_FIRST, 2],
           ['w32', BT.BC + BT.B_BOTTOM_BLINK, -5], ['bottomdraw'],
           ['topicon', _text(r).hex(), -2, 3], ['topexec'], ['topexec'], ['topdraw'], ['bottomend'], ['bottomdraw']]
    case['args'] = {'ops': _redraw(ops)}
    return case


def edge_bparam(r):
    """The status counters on the second layout (+0x14 = 1, both sides) and the skill window with no
    lists (mode 3)."""
    case = gen_bparam(r)
    mem = M.decode(case['state']['world'])
    for k in range(BT.N_ACT):
        a = BT.BC + BT.ACT0 + BT.ACT_SIZE * k
        mem.w8(a, 1)
        mem.w32(a + BT.A_STATUS, 0)
        mem.w8(a + 0xb9, 0)
        mem.w8(a + BT.A_STATUS2, 1)
        mem.w8(a + 0x504, 0)
        mem.w32(a + 0x14, 1 if k % 2 else 0)
        mem.w8(mem.u64(a + BT.A_OBJ) + 0x8e, 1)
    tm = M.GC_BASE + D.GC_TEXMAN
    if mem.s32(tm + 8) < 3:
        mem.w32(tm + 8, 4)
        mem.w64(tm, mem.u64(tm) or mem.u64(M.GC_BASE + D.GC_ANMCTRL))
    mem.w32(BT.BC + BT.B_MENU_MODE, 3)
    mem.w64(BT.BC + BT.B_LISTS, 0)
    case['state']['world'] = M.encode(mem)
    case['args'] = {'ops': [['status'], ['skill'], ['sync', 1], ['status'], ['w32', BT.BC + BT.B_FLAGS, 4], ['status'],
                            ['skill']]}
    return case


def edge_top_len(r):
    """``StartTopMessage``'s ``__strcpy_chk``: 255 bytes fit."""
    case = gen_bmsg(r)
    case['args'] = {'ops': _redraw([['top', (b'a' * 255).hex(), 5], ['topdraw']])}
    return case


def edge_top_abort(r):
    """``StartTopMessage``'s ``__strcpy_chk``: 256 bytes abort."""
    case = gen_bmsg(r)
    case['args'] = {'ops': [['top', (b'b' * 256).hex(), 5], ['topdraw']]}
    return case


def edge_skill(r):
    """``DrawSkillInfoWindow`` in every mode with a chooser, its list and a selected entry: a spell
    (kinds 2 and other), an item, the item already chosen, the item list (box kind 4) and the
    equipment slot (box kind 6)."""
    while True:                                         # a world with the lists and the slot's entries
        case = gen_bparam(r)
        m = M.decode(case['state']['world'])
        lists = m.u64(BT.BC + BT.B_LISTS)
        if lists and m.u64(lists + 0x120 * 2 + 200) and m.u64(m.u64(BT.BC + BT.B_MENUS) + 0x198):
            break
    cur = BT.BC + BT.ACT0 + BT.ACT_SIZE * 1
    m.w64(BT.BC + BT.B_CUR, cur)
    m.w8(cur, 1)
    m.w32(cur + 0x478, 1)
    l2, menus = m.u64(BT.BC + BT.B_LIST2), m.u64(BT.BC + BT.B_MENUS)
    blk = lists + 0x120 * 2                            # the chooser's slot 1: blk0 + 0x120
    items = m.u64(blk + 200)
    for j, ident in enumerate((1, 5, 31, 2, 7, 1, 3, 4)):
        m.w32(items + 0x18 * j + 0x10, ident)
    m.w8(blk + 0xb8, 1)
    m.w32(blk + 0xbc, 5)
    box = m.u64(menus + 0x198)
    it = m.u64(lists + 0x5a0 + 200)
    for j in range(8):
        m.w32(it + 0x18 * j + 0x10, j + 1)
    case['state']['world'] = M.encode(m)
    sel = lists + 0x120 + 0x218
    ops = []
    for mode, k in ((2, 0), (2, 1), (2, 2), (3, 0), (3, 1), (3, 3)):
        ops += [['w32', BT.BC + BT.B_MENU_MODE, mode], ['w32', sel, k], ['skill']]
    ops += [['w32', BT.BC + BT.B_MENU_MODE, 4], ['w32', box + 8, 4], ['w32', lists + 0x698, 2], ['skill'],
            ['w32', BT.BC + BT.B_MENU_MODE, 5], ['w32', box + 8, 6], ['w32', l2 + 0xb0, 1], ['skill'],
            ['w32', l2 + 0xb0, 3], ['skill']]
    case['args'] = {'ops': ops + [['sync', 1]] + ops}
    return case


GEN = {'bmsg': gen_bmsg, 'bparam': gen_bparam, 'bmenu': gen_bmenu, 'bwin': gen_bwin, 'bdamage': gen_bdamage}
EDGES = {'bmsg': (edge_bmsg, edge_top_len, edge_top_abort), 'bparam': (edge_bparam, edge_skill)}
EXPORT_N = {'bmsg': 40, 'bparam': 50, 'bmenu': 30, 'bwin': 30, 'bdamage': 40}


def run(o, case):
    return arm_battle(o, case), BV.model_vector(case)


def cmd_diff(o, a):
    fams = a.family.split(',') if a.family else list(GEN)
    bad = 0
    for fam in fams:
        r = random.Random(f'{a.seed}:{fam}')
        edges = [f(random.Random(f'{a.seed}:{fam}:edge{k}')) for k, f in enumerate(EDGES.get(fam, ()))]
        ok, first = 0, None
        for i in range(a.n + len(edges)):
            case = GEN[fam](r) if i < a.n else edges[i - a.n]
            got, exp = run(o, case)
            got, exp = json.loads(json.dumps(got)), json.loads(json.dumps(exp))
            if got == exp:
                ok += 1
            elif first is None:
                first = (i, MT._diff_keys(got, exp), case['args']['ops'])
        bad += a.n + len(edges) - ok
        print(f'{fam:10s} {ok}/{a.n + len(edges)} match', flush=True)
        if first:
            print('   first:', json.dumps(first)[:1500], flush=True)
    return bad


def cmd_export(o, a):
    with open(a.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': BV.SCHEMA,
           'about': 'Synthetic GameClass + BattleClass worlds (13 actors, their objects, the enemy table, menu '
                    'lists, widgets, effects), fonts and graphics states + what the ORIGINAL FFD Android battle '
                    'text routines do (libjniproxy.so arm64 under Unicorn, tools/btltext_oracle.py). No game '
                    'data. Replay: ffd.battle.text_vectors.replay, tests/test_battle_text.py.',
           'so_sha256': sha, 'seed': a.seed, 'vectors': []}
    bad = []
    for fam in (a.family.split(',') if a.family else list(GEN)):
        r = random.Random(f'{a.seed}:{fam}')
        edges = [f(random.Random(f'{a.seed}:{fam}:edge{k}')) for k, f in enumerate(EDGES.get(fam, ()))]
        for i in range(EXPORT_N[fam] + len(edges)):
            case = GEN[fam](r) if i < EXPORT_N[fam] else edges[i - EXPORT_N[fam]]
            got, exp = run(o, case)
            got = json.loads(json.dumps(got))
            if got != json.loads(json.dumps(exp)):
                bad.append((fam, i))
                print('DISAGREE', fam, i, flush=True)
                continue
            case['expect'] = BV.compact(got)
            ok, _ = BV.replay(json.loads(json.dumps(case)))
            if not ok:
                bad.append((fam, i, 'replay'))
                continue
            out['vectors'].append(case)
        print(fam, 'done', flush=True)
    if bad:
        raise SystemExit(f'{len(bad)} cases disagree: {bad}')
    with open(a.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {a.out}: {len(out['vectors'])} vectors")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    d = sub.add_parser('diff')
    d.add_argument('--n', type=int, default=50)
    d.add_argument('--family', default='')
    d.add_argument('--seed', default='20261103')
    e = sub.add_parser('export-vectors')
    e.add_argument('--out', default=FIXTURE)
    e.add_argument('--family', default='')
    e.add_argument('--seed', default='20261103')
    a = ap.parse_args(argv)
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn + pyelftools + capstone')
    o = BattleTextOracle(a.so)
    return 1 if (cmd_diff if a.cmd == 'diff' else cmd_export)(o, a) else 0


if __name__ == '__main__':
    sys.exit(main())
