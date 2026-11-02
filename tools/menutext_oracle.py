#!/usr/bin/env python3
"""menutext_oracle.py — the ORIGINAL menu-drawing routines of FFD Android under emulation,
every OpenGL ES call and every JNI call logged, diffed against the menu-text models
(``ffd/text/tokens.py`` …, replay :mod:`ffd.menus.text_vectors`).

Built on ``text_oracle.py``: the font, the string routines and the Java side (the synthetic
:class:`ffd.text.vectors.SynthFont`) are the same.  Each case carries a **world** — the synthetic
GameClass image at ``0x5000_0000`` and the tables, strings and objects it points at — that the
harness maps at the same addresses the model reads, so a pointer means the same on both sides.
Windows, icons, sprites and images are recorded calls with their arguments; everything that
draws text runs natively down to the GL calls.  ``FieldClass::GetReferenceVariable`` and
``BattleClass::BSC_GetValue`` answer from seeds (:func:`ffd.menus.text_vectors.syn_ref_var`).
A NULL ``%s`` prints ``(null)`` (bionic).  A run that aborts (``__vsprintf_chk``,
``__memcpy_chk``) or never ends is compared as ``'hang'``.

Families (``ffd.menus.text_vectors.FAMILIES``):

* ``token`` — ``StrParseMessageOneLine``, ``StrParseMessage``, ``StrParseLine``,
  ``StrParseWords``, ``StrParseRegular``, ``StrRegularToType``, ``StrGetTagEnd``,
  ``StrGetRegularName``, ``GetUserMemberString``, ``GetSystemMessage``, ``ATOI``,
  ``GetTokenCount``, ``SplitString``, ``GetTokenRemoveString``, ``GetTokenChangeString`` on
  synthetic tagged strings, members, jobs, items, abilities and magic.

No game data: every string, table and member is synthetic.

    python tools/menutext_oracle.py diff [--n N] [--family F] [--seed S]
    python tools/menutext_oracle.py export-vectors [--out FILE] [--family F]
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

import text_oracle as TO  # noqa: E402
from arm_harness import DEFAULT_SO, HAVE_DEPS  # noqa: E402
from ffd.effects.keyframe import f32  # noqa: E402
from ffd.menus import mem as M  # noqa: E402
from ffd.menus import draw as D  # noqa: E402
from ffd.menus import screens as S  # noqa: E402
from ffd.menus import text_vectors as MV  # noqa: E402
from ffd.menus import screens_items as SI  # noqa: E402
from ffd.menus import screens_jobs as SJ  # noqa: E402
from ffd.menus import screens_misc as SX  # noqa: E402
from ffd.menus import screens_shop as SH  # noqa: E402
from ffd.menus import screens_save as SV  # noqa: E402
from ffd.menus import widgets as W  # noqa: E402
from ffd.text import tokens as T  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(HERE), 'tests', 'fixtures', 'menu_text_vectors.json')
GC_ = '_ZN9GameClass'
TSYM = {
    'oneline': GC_ + '22StrParseMessageOneLineEPKc', 'parse3': GC_ + '15StrParseMessageEPKciPS1_',
    'parse2': GC_ + '15StrParseMessageEPKcPS1_', 'line': GC_ + '12StrParseLineEPKci',
    'words': GC_ + '13StrParseWordsEPKci', 'regular': GC_ + '15StrParseRegularEPKc',
    'totype': GC_ + '16StrRegularToTypeEPKc', 'tagend': GC_ + '12StrGetTagEndEPKci',
    'name': GC_ + '17StrGetRegularNameEii', 'member': GC_ + '19GetUserMemberStringEi',
    'sysmes': GC_ + '16GetSystemMessageEi', 'atoi': '_Z4ATOIPKc',
    'count': GC_ + '13GetTokenCountEPKcS1_', 'split': GC_ + '11SplitStringEPKcS1_Ri',
    'remove': GC_ + '20GetTokenRemoveStringEPKcS1_', 'change': GC_ + '20GetTokenChangeStringEPKccc',
    'setmember': GC_ + '13SetUserMemberER13MEMBER_STATUS', 'setvalue': GC_ + '12SetUserValueEii',
    'setmessage': GC_ + '14SetUserMessageEiPKc', 'lvparam': GC_ + '10GetLvParamEii',
    'replace': '_Z7replacePccc',
}
G3_ = '_ZN13MtxGraphics3D'
MC_ = '_ZN9MenuClass'
SSYM = {
    'status': MC_ + '10DrawStatusEP13MtxGraphics3DP13MEMBER_STATUSi', 'main': MC_ + '12DrawMainMenuEP13MtxGraphics3Di',
    'widget': MC_ + '10DrawWidgetEP13MtxGraphics3D', 'lr': MC_ + '6DrawLREib', 'edge5': MC_ + '8DrawEdgeEiiiib',
    'edge1': MC_ + '8DrawEdgeEi', 'flat5': MC_ + '14DrawFlatButtonEiiiib', 'flat2': MC_ + '14DrawFlatButtonEib',
    'scroll': MC_ + '16DrawScrollCursorEP13MtxGraphics3D', 'manim': MC_ + '18Draw_MenuAnimationEiiii',
    'icons': MC_ + '18DrawPlayerIconListEP13MtxGraphics3D',
    'abdata': MC_ + '15DrawAbilityDataEP13MtxGraphics3DP19PASSIVEABILITY_DATAiiii',
    'abwin': MC_ + '17DrawAbilityWindowEP13MtxGraphics3DP13MEMBER_STATUSiiibbb',
    'minfo': GC_ + '14DrawMemberInfoER13MEMBER_STATUSP10MtxAnmCtrliii',
    'minfosub': GC_ + '17DrawMemberInfoSubER13MEMBER_STATUSR10MtxAnmCtrlii',
    'minfosub2': GC_ + '18DrawMemberInfoSub2ER13MEMBER_STATUSR10MtxAnmCtrlii',
}
SNATIVE = tuple(SSYM.values()) + tuple(GC_ + s for s in (
    '18GetPartyMemberDataEi', '16GetPartyMemberIDEi', '12GetMemberNumEv', '8GetMoneyEv', '10GetMapNameEi',
    '10GetJobDataEi', '11GetItemDataEi', '21GetPassiveAbilityDataEi', '21GetCommandAbilityDataEi',
    '10GetMgcDataEi', '12IsListSelectEi', '17IsAbilitySetCheckEi', '10IsLearnJobEi', '9GetMemoryEi',
    '9ModeCheckEi', '22GetFusionToInvokeMagicEi', '8DrawIconEP13MtxGraphics3Diffiiii', '10DrawCursorEiiiib',
    '10DrawCursorEiiii', '10DrawCursorEiib', '10DrawCursorEii', '10DrawButtonEP13MtxGraphics3Diiiiibi',
    '9DrawAnimeER10MtxAnmCtrl', '8fillRectEiiii', '8FillRectEiiii', '8setColorEi', '8SetColorEi',
    '8SetColorEP13MtxGraphics3Di')) + (MC_ + '15check_jobMasterEP13MEMBER_STATUSi',
                                       '_ZN10MtxAnmCtrl10SetAnimeIDEi')
ISYM = {
    'item': MC_ + '8DrawItemEP13MtxGraphics3D', 'menuitem': MC_ + '12DrawMenuItemEP9ITEM_DATAiiii',
    'itemdata': MC_ + '12DrawItemDataEP9ITEM_DATAii', 'detail': MC_ + '14DrawItemDetailEP9ITEM_DATA',
    'usesel': MC_ + '17DrawUseSelectCharEP13MtxGraphics3Diiib', 'magic': MC_ + '9DrawMagicEP13MtxGraphics3D',
    'mhelp': MC_ + '13DrawMagicHelpEP13MtxGraphics3Diii', 'equip': MC_ + '9DrawEquipEP13MtxGraphics3D',
}
#: the widget items' Draw (vtable +0x60), by class
WDRAW = {c: '_ZN%d%s4DrawER13MtxGraphics3D' % (len(c), c) for c in W.CLASSES if c != 'JobsMenuSlidePad'}
VSYM = {'scene': GC_ + '13SaveSceneDrawEP13MtxGraphics3D', 'list': GC_ + '16DrawSaveSlotListEv',
        'slot': GC_ + '12DrawSaveSlotEib', 'info': GC_ + '16DrawSaveSlotInfoEP13MtxGraphics3Di',
        'icon': GC_ + '12DrawSaveIconEP13MtxGraphics3Diii', 'dialog': GC_ + '10DialogDrawEP13MtxGraphics3D',
        'input': GC_ + '15InputDialogDrawEP13MtxGraphics3D', 'title': GC_ + '14TitleSceneDrawEP13MtxGraphics3D',
        'spr6': GC_ + '13DrawCursorSprEiiiiib', 'spr5': GC_ + '13DrawCursorSprEiiiii', 'spr4': GC_ + '13DrawCursorSprEiiib',
        'spr3': GC_ + '13DrawCursorSprEiii'}
STUB_SLOTIMG = GC_ + '22ReadSaveSceneSlotImageEibbb'
REC_EFC = '_ZN10MtxEfcCtrl4DrawER13MtxGraphics3DP8matrix44'
REC_SPR = '_ZN11SpriteClass8ImgUVSetEiiiiiiiiii'
HSYM = {'shop': MC_ + '8DrawShopEP13MtxGraphics3D', 'bg': MC_ + '10DrawShopBgEP13MtxGraphics3D',
        'money': MC_ + '16DrawShopTopMoneyEP13MtxGraphics3D', 'tcursor': MC_ + '17DrawShopTopCursorEP13MtxGraphics3D',
        'chara': MC_ + '13DrawShopCharaEP13MtxGraphics3D', 'buy': MC_ + '15DrawShopItemBuyEP13MtxGraphics3D',
        'info': MC_ + '16DrawShopItemInfoEP13MtxGraphics3D', 'ebuy': MC_ + '23DrawShopItemEtcRightBuyEP13MtxGraphics3D',
        'count': MC_ + '17DrawShopItemCountEP13MtxGraphics3D', 'confirm': MC_ + '19DrawShopItemConfirmEP13MtxGraphics3D',
        'seal': MC_ + '16DrawShopItemSealEP13MtxGraphics3D', 'tmsg': MC_ + '18DrawShopTopMessageEP13MtxGraphics3D', 'eseal': MC_ + '24DrawShopItemEtcRightSealEP13MtxGraphics3D'}
XSYM = {'menu': MC_ + '8DrawMenuEP13MtxGraphics3D', 'config': MC_ + '10DrawConfigEP13MtxGraphics3D',
        'name': MC_ + '13DrawNameInputEP13MtxGraphics3D', 'wmap': MC_ + '12DrawWorldMapEP13MtxGraphics3D',
        'ictrl': MC_ + '16DrawMenuItemCtrlEP13MtxGraphics3Di', 'hcol': MC_ + '14DrawHelpColumnEP13MtxGraphics3D',
        'hpage': MC_ + '12DrawHelpPageEP13MtxGraphics3D', 'help': MC_ + '8DrawHelpEP13MtxGraphics3D'}
STUB_FLAG = '_ZN10FieldClass13IsFlagEnabledEii'
STUB_CHARA = '_ZN10FieldClass17GetCharaOfEventIDEi'
STUB_SHOW = '_ZN10FieldClass11IsCharaShowEPi'
JSYM = {'ability': MC_ + '11DrawAbilityEP13MtxGraphics3D', 'job': MC_ + '7DrawJobEP13MtxGraphics3D'}
WNATIVE = tuple(JSYM.values()) + tuple(XSYM.values()) + tuple(HSYM.values()) + tuple(VSYM.values()) + (
    MC_ + '18set_windowListDataEPii', G3_ + '11FillEllipseEiifiiiiii') + (
    '_ZN10FieldClass14GetMessageDataEi', GC_ + '18IsLearnMagicGlobalEi') + (
    GC_ + '20GetHelpMessageColumnEi', GC_ + '18GetHelpMessageLineEiii', '_Z10GetTexturei',
    GC_ + '13DrawIconAnimeEP13MtxGraphics3Diiffiiii', G3_ + '5ScaleEffff') + ('_ZN10MenuWidget7GetItemEi', '_ZN10MenuWidget4DrawER13MtxGraphics3D') + tuple(WDRAW.values()) + (
    '_ZN8MenuItem13CalcScrollMinEv', '_ZN7vector2plERKS_', GC_ + '11GetIconSizeEiRiS0_', GC_ + '14DrawMoveCursorEiii',
    GC_ + '10DrawIconExEP13MtxGraphics3Diffiiiiii', MC_ + '11IsPartEquipEii', MC_ + '10IsBothHandEii',
    GC_ + '13GetSystemSaveEi', G3_ + '8DrawLineER7vector3S1_ii')
LSYM = {
    'draw': GC_ + '14DrawLayoutDataEP13MtxGraphics3Diii', 'draw3': GC_ + '14DrawLayoutDataEiii',
    'list': GC_ + '18DrawLayoutDataListEiiii', 'cursor': GC_ + '16DrawLayoutCursorEP13MtxGraphics3Diii',
    'param': GC_ + '18GetLayoutDataParamEii', 'lparam': GC_ + '14GetLayoutParamEi',
    'menubg': GC_ + '10DrawMenuBGEP13MtxGraphics3D', 'setanim': GC_ + '16SetUserAnimationEiR10MtxAnmCtrl',
}
NATIVE = tuple(TSYM.values()) + tuple(LSYM.values()) + SNATIVE + tuple(ISYM.values()) + WNATIVE + (
    GC_ + '8_sprintfEPKcz', '_ZN17MtxTextureManager3GetEi', '_ZN7color4b6ToRGBAEv',
    G3_ + '8FillRectEiiiiiiii', G3_ + '8FillRectEiiii', GC_ + '10DrawWindowEiiii', GC_ + '8FillRectEiiii')
#: recorded calls: symbol -> (name, decoder of the stub's arguments)
REC_UV = '_ZN10MtxAnmData10DrawUVDataER13MtxGraphics3DPP10MtxTextureiR7vector3iii'
REC_IMAGE = G3_ + '9DrawImageER10MtxTextureffffffffii'
REC_ANM = '_ZN10MtxAnmCtrl4DrawER13MtxGraphics3D'
REC_WINDOW = GC_ + '10DrawWindowEP13MtxGraphics3Diiiii'
REC_BORDER = GC_ + '16DrawBorderWindowEP13MtxGraphics3Diiiiiiib'
REC_FRAME = GC_ + '15DrawWindowFrameEP13MtxGraphics3Diiiiiii'
REC_SCROLL = GC_ + '13DrawScrollBarEP13MtxGraphics3Diiiiiii'
REC_ANMDATA = '_ZN10MtxAnmData4DrawER13MtxGraphics3DPP10MtxTextureiiR7vector3ii'
REC_UVEX = '_ZN10MtxAnmData12DrawUVDataExER13MtxGraphics3DPP10MtxTextureiiiiiiii'
STUB_UVSIZE = '_ZN10MtxAnmData13GetUVDataSizeEiRiS0_S0_S0_'
STUB_SAVE = '_ZN10FieldClass13IsSaveEnabledEv'
STUB_TELEPORT = '_ZN10FieldClass17IsTeleportEnabledEv'
RECORDED = {REC_UV, REC_IMAGE, REC_ANM, REC_WINDOW, REC_BORDER, REC_FRAME, REC_SCROLL, REC_ANMDATA, REC_UVEX}
STUB_REF = '_ZN10FieldClass20GetReferenceVariableEiii'
STUB_BSC = '_ZN11BattleClass12BSC_GetValueEii'

if HAVE_DEPS:
    from unicorn import UcError

    class MenuTextOracle(TO.TextOracle):
        def __init__(self, so_path=DEFAULT_SO):
            super().__init__(so_path)
            self.native = tuple(self.native) + NATIVE
            self.uc.mem_map(M.WORLD_BASE, M.WORLD_SIZE)
            self.uc.mem_map(MV.SCRATCH, 0x10000)
            self.write(0x317480, struct.pack('<721f', *MV.SYN_SINE_VALUES))   # the synthetic sine table
            self._world_used = []
            self.scratch_top = MV.SCRATCH

        def put_scratch(self, s: bytes) -> int:
            """A string at the address the model's scratch pool gives it."""
            a = self.scratch_top
            self.uc.mem_write(a, s + b'\0')
            self.scratch_top = a + len(s) + 1
            return a

        def is_native(self, name):
            return (name not in RECORDED and name not in (STUB_UVSIZE, STUB_SLOTIMG, REC_EFC, REC_SPR)
                    and super().is_native(name))

        def load_world(self, mem: M.Mem):
            for b, n in self._world_used:
                self.uc.mem_write(b, bytes(n))
            self._world_used = []
            self.uc.mem_write(MV.SCRATCH, bytes(self.scratch_top - MV.SCRATCH))
            self.scratch_top = MV.SCRATCH
            for b, d in mem.regions():
                self.uc.mem_write(b, bytes(d))
                self._world_used.append((b, len(d)))

        def read_world(self, like: M.Mem) -> M.Mem:
            out = M.Mem()
            for b, d in like.regions():
                out.map(b, self.uc.mem_read(b, len(d)))
            return out
else:                                                   # pragma: no cover
    MenuTextOracle = None


# ================================================================== harness side ===
def _cstr(o, a, limit=0x10000):
    """The NUL-terminated bytes at *a*, read a page at a time (never past mapped memory)."""
    out = bytearray()
    while len(out) < limit:
        n = 0x1000 - (a & 0xfff)
        chunk = o.read(a, n)
        k = chunk.find(b'\0')
        if k >= 0:
            return bytes(out + chunk[:k])
        out += chunk
        a += n
    return bytes(out)


def _vsprintf(o, fmt, va):
    """``text_oracle._vsprintf`` with bionic's ``(null)`` for a NULL ``%s``."""
    out, pos = bytearray(), 0
    for m in TO._CSPEC.finditer(fmt):
        out += fmt[pos:m.start()]
        pos = m.end()
        fl, w, p, ln, cv = m.groups()
        if cv == b'%':
            out += b'%'
            continue
        spec = b'%' + fl + (w or b'') + (b'.' + p if p is not None else b'')
        if cv in (b'd', b'i'):
            v = va.int()
            v = v - (1 << 32) if v >> 31 else v
            out += (spec + b'd') % v
        elif cv == b's':
            a = va.ptr()
            out += (spec + b's') % (b'(null)' if a == 0 else _cstr(o, a))
        else:
            raise RuntimeError(f'unexpected conversion {cv!r} in {fmt!r}')
    out += fmt[pos:]
    return bytes(out)


def _menu_stubs(o, case):
    R = o.retval
    syn = case['state'].get('syn', {})
    ref, bsc = MV.syn_ref_var(syn.get('ref', 0)), MV.syn_bsc_value(syn.get('bsc', 0))
    o.mcalls = []

    def vsprintf_chk(a):
        out = _vsprintf(o, _cstr(o, a[3]), TO._va(o, a[4]))
        if len(out) + 1 > (a[2] & 0xffffffffffff):
            raise TO._Hang()
        o.write(a[0], out + b'\0')
        return len(out)
    R['__vsprintf_chk'] = vsprintf_chk

    def strchr(a):
        s = _cstr(o, a[0])
        c = a[1] & 0xff
        if c == 0:
            return a[0] + len(s)
        k = s.find(bytes([c]))
        return 0 if k < 0 else a[0] + k
    R['strchr'] = strchr
    R['strlen'] = lambda a: len(_cstr(o, a[0]))

    def strstr(a):
        h, n = _cstr(o, a[0]), _cstr(o, a[1])
        k = h.find(n)
        return 0 if k < 0 else a[0] + k
    R['strstr'] = strstr
    R['_ZN3App17setMemoryListTypeEi'] = lambda a: 0
    R['_ZN3App19resetMemoryListTypeEv'] = lambda a: 0

    def ref_var(a):
        n = o.s32(a[3])
        o.mcalls.append(['GetReferenceVariable', n])
        return ref(n) & 0xffffffff
    R[STUB_REF] = ref_var

    def bsc_value(a):
        k, n = o.s32(a[1]), o.s32(a[2])
        o.mcalls.append(['BSC_GetValue', k, n])
        return bsc(k, n) & 0xffffffff
    R[STUB_BSC] = bsc_value
    sv, tv = MV.syn_flag(syn.get('save', 0)), MV.syn_flag(syn.get('tele', 0))

    def save(a):
        o.mcalls.append(['IsSaveEnabled'])
        return sv()
    R[STUB_SAVE] = save

    def tele(a):
        o.mcalls.append(['IsTeleportEnabled'])
        return tv()
    R[STUB_TELEPORT] = tele
    isz = MV.syn_icon_size(syn.get('icon', 0))

    def uv_size(a):
        i = o.s32(a[1])
        w, h = isz(i)
        o.w32(a[4], w)
        o.w32(a[5], h)
        o.mcalls.append(['GetUVDataSize', i])
        return 0
    R[STUB_UVSIZE] = uv_size
    fl, sh = MV.syn_flag2(syn.get('flag', 0)), MV.syn_show(syn.get('show', 0))

    def flag(a):
        o.mcalls.append(['IsFlagEnabled', o.s32(a[1]), o.s32(a[2])])
        return fl(o.s32(a[1]), o.s32(a[2]))
    R[STUB_FLAG] = flag

    def chara(a):
        o.mcalls.append(['GetCharaOfEventID', o.s32(a[1])])
        tab = syn.get('charas', 0)
        return o.r64(tab + 8 * (o.s32(a[1]) & 7)) if tab else 0
    R[STUB_CHARA] = chara

    def show(a):
        o.mcalls.append(['IsCharaShow', a[1]])
        return sh(a[1])
    R[STUB_SHOW] = show
    rs = MV.syn_flag2(syn.get('slots', 0))

    def slot_image(a):
        args = [o.s32(a[1]), a[2] & 1, a[3] & 1, a[4] & 1]
        o.mcalls.append(['ReadSaveSceneSlotImage'] + args)
        return rs(args[0], args[3])
    R[STUB_SLOTIMG] = slot_image
    for addr, hx in case['state'].get('so_strings', {}).items():      # the .so's literals, replaced
        o.write(int(addr, 16), bytes.fromhex(hx) + b'\0')
    for name, (size, v) in case['state'].get('globals', {}).items():
        (o.w8 if size == 1 else o.w32)(o.syms[name], v)


def _record_stubs(o):
    """Windows, sprites, images and animation controllers as recorded calls (into ``o.gl``)."""
    R, log = o.retval, o.gl
    s32 = o.s32

    def uv(a):
        v = a[4]
        log.append(['DrawUVData', a[0], a[2], s32(a[3])] + [o.read(v + 4 * k, 4).hex() for k in range(3)]
                   + [s32(a[5]), s32(a[6]), s32(a[7])])
        return 0
    R[REC_UV] = uv
    R[REC_IMAGE] = lambda a: log.append(['DrawImage', a[1]] + [TO.GO._hx(o.sbits(k)) for k in range(8)]
                                        + [s32(a[2]), s32(a[3])]) or 0
    R[REC_ANM] = lambda a: log.append(['MtxAnmCtrl::Draw', a[0]]) or 0
    R[REC_WINDOW] = lambda a: log.append(['DrawWindow'] + [s32(a[k]) for k in range(2, 7)]) or 0

    def stack(k):
        return o.r64(o.sp() + 8 * k)
    R[REC_BORDER] = lambda a: log.append(['DrawBorderWindow'] + [s32(a[k]) for k in range(2, 8)]
                                         + [s32(stack(0)), stack(1) & 1]) or 0
    R[REC_FRAME] = lambda a: log.append(['DrawWindowFrame'] + [s32(a[k]) for k in range(2, 8)]
                                        + [s32(stack(0))]) or 0
    R[REC_SCROLL] = lambda a: log.append(['DrawScrollBar'] + [s32(a[k]) for k in range(2, 8)]) or 0

    def anmdata(a):
        v = a[5]
        log.append(['MtxAnmData::Draw', a[0], a[2], s32(a[3]), s32(a[4])]
                   + [o.read(v + 4 * k, 4).hex() for k in range(3)] + [s32(a[6]), s32(a[7])])
        return 0
    R[REC_ANMDATA] = anmdata
    R[REC_EFC] = lambda a: log.append(['MtxEfcCtrl::Draw', a[0]]) or 0
    R[REC_SPR] = lambda a: log.append(['SpriteClass::ImgUVSet'] + [s32(a[k]) for k in range(1, 8)]
                                      + [s32(stack(k)) for k in range(3)]) or 0
    R[REC_UVEX] = lambda a: log.append(['DrawUVDataEx', a[0], a[2]] + [s32(a[k]) for k in range(3, 8)]
                                       + [s32(stack(k)) for k in range(3)]) or 0


def _arm_env(o, case):
    """Graphics, font and App as in ``text_oracle``; the world mapped; the GameClass's graphics
    pointer and ``g_myApplet`` (→ the GameClass at ``0x5000_0000``, +8 the font)."""
    st = case['state']
    java = TO.SynthFont(**st['java'])
    o.clear_heap()
    o.null_hits.clear()
    o.retval = {}
    TO._stubs(o, java)
    _menu_stubs(o, case)
    _record_stubs(o)
    gs = st['gfx']
    g = TO.GO.install_gfx(o, gs)
    o.write(g + TO.G_VIEWPORT, struct.pack('<2f', *gs['viewport']))
    if 'origin' in gs:                                  # the screen's origin, viewport and ratio (scissors)
        o.write(g + TO.G_ORIGIN, struct.pack('<4f', *(list(gs['origin']) + list(gs['viewport']))))
        o.write(g + TO.G_RATIO, struct.pack('<2f', *gs['ratio']))
        o.w64(g + TO.G_RT, 0)
    fp = 0
    if st.get('font'):
        fs = st['font']
        fp = o.alloc(TO.FONT_SIZE)
        o.call(o.syms[TO.SYM['init']], fp)
        o.write(fp + 0xe8, struct.pack('<f', f32(fs['scale'])))
        o.w8(fp + 0xec, fs['shadow'])
        o.call(o.syms[TO.SYM['create']], fp, fs['size'], max_ins=40_000_000)
        o.call(o.syms[TO.SYM['lang']], fp, fs['lang'])
    o.w64(g + TO.G_FONT, fp)
    mem = M.decode(st['world'])
    o.load_world(mem)
    gc = M.GC_BASE
    o.w64(gc + TO.GC_GFX, g)
    app = o.alloc(16)
    o.w64(app, gc)
    o.w64(app + 8, fp)
    o.w64(o.syms['g_myApplet'], app)
    before = o.read_world(mem)
    o.vtables = []
    for a in st.get('vtables', ()):                     # class tags -> the real vtables
        tag = mem.u64(a)
        cls = W.TAG_CLASS[tag]
        real = o.syms['_ZTV%d%s' % (len(cls), cls)] + 0x10
        o.w64(a, real)
        o.vtables.append((a, tag, real))
    return g, fp, gc, mem, before


def _out(o, g, fp, mem, before, ret):
    after = o.read_world(mem)
    for a, tag, real in getattr(o, 'vtables', ()):
        if after.u64(a) == real:
            after.w64(a, tag)
    # the env's own pointer writes are in `before`, so the diff is the routine's
    ustr = []
    for k in range(16):
        a = after.u64(M.GC_BASE + T.GC_STRS + 8 * k)
        try:
            ustr.append(None if a == 0 else _cstr(o, a).hex())
        except UcError:                                 # a garbage pointer: the model says 'bad' too
            ustr.append('bad')
    out = {'ret': ret, 'ustr': ustr, 'world': M.diff(MV.mask_slots(before), MV.mask_slots(after)),
           'calls': o.mcalls}
    if fp:
        out.update({'gl': o.gl, 'java': o.java, 'font': TO.font_state(o, fp)})
    return out


def _s(o, a):
    return None if a == 0 else _cstr(o, a).hex()


def arm_token(o, case, max_ins=20_000_000):
    g, fp, gc, mem, before = _arm_env(o, case)
    ret = []

    def call(name, *args):
        return o.call(o.syms[TSYM[name]], *args, max_ins=max_ins)
    for op in case['args']['ops']:
        k, a = op[0], op[1:]
        n0 = len(ret)
        p = TO._put_str(o, bytes.fromhex(a[0])) if a and isinstance(a[0], str) else 0
        try:
            if k == 'oneline':
                ret.append(_s(o, call('oneline', gc, p)))
            elif k == 'line':
                ret.append(_s(o, call('line', gc, p, a[1])))
            elif k in ('parse', 'parse2'):
                out = o.alloc(8 * 256)
                if k == 'parse':
                    call('parse3', gc, p, a[1], out)
                else:
                    call('parse2', gc, p, out)
                lines = []
                for i in range(256):
                    q = o.r64(out + 8 * i)
                    if q == 0:
                        break
                    lines.append(_s(o, q))
                ret.append(lines)
            elif k == 'words':
                ret.append(_s(o, call('words', gc, p, a[1])))
            elif k == 'regular':
                ret.append(_s(o, call('regular', gc, p)))
            elif k == 'totype':
                ret.append(o.s32(call('totype', gc, p)))
            elif k == 'tagend':
                ret.append(o.s32(call('tagend', gc, p, a[1])))
            elif k == 'name':
                ret.append(_s(o, call('name', gc, a[0], a[1])))
            elif k == 'member':
                ret.append(_s(o, call('member', gc, a[0])))
            elif k == 'sysmes':
                ret.append(_s(o, call('sysmes', gc, a[0])))
            elif k == 'atoi':
                ret.append(o.s32(call('atoi', p)))
            elif k == 'count':
                ret.append(o.s32(call('count', gc, p)))
            elif k == 'split':
                cnt = o.alloc(16)
                arr = call('split', gc, p, p, cnt)
                ret.append([_s(o, o.r64(arr + 8 * i)) for i in range(o.r32(cnt, True))])
            elif k == 'remove':
                ret.append(_s(o, call('remove', gc, p, p)))
            elif k == 'change':
                ret.append(_s(o, call('change', gc, p, a[1] & 0xff, a[2] & 0xff)))
            elif k == 'setmember':
                call('setmember', gc, gc + T.GC_MEMBERS + a[0] * T.MEMBER_SIZE)
                ret.append(None)
            elif k == 'nomember':
                o.w64(gc + T.GC_MEMBER, 0)
                ret.append(None)
            elif k == 'setvalue':
                call('setvalue', gc, a[0], a[1])
                ret.append(None)
            elif k == 'sync':
                o.call(o.syms[TO.SYM['sync']], fp, a[0], max_ins=max_ins)
                ret.append(None)
            else:
                raise ValueError(k)
            if o.null_hits:
                raise TO._Hang()
        except (TO._Hang, UcError, MemoryError):           # MemoryError: a negative-size _MALLOC
            del ret[n0:]
            ret.append('hang')
            break
        if o.uc.reg_read(TO._PC) != TO._SENT:
            del ret[n0:]
            ret.append('hang')
            break
    if 'hang' in ret:
        return {'ret': ret}
    return _out(o, g, fp, mem, before, ret)


def _run_ops(o, case, handle, max_ins=40_000_000):
    """Run a program: *handle(op)* returns the op's result; aborts, crashes, runaway word wraps and
    NULL reads end it as ``'hang'``."""
    g, fp, gc, mem, before = _arm_env(o, case)
    ret = []
    for op in case['args']['ops']:
        n0 = len(ret)
        o.draw_calls, o.draw_limit = 0, 3000
        try:
            if op[0] == 'sync':
                o.call(o.syms[TO.SYM['sync']], fp, op[1], max_ins=max_ins)
                ret.append(None)
            else:
                ret.append(handle(op, g, gc, max_ins))
            if o.null_hits:
                raise TO._Hang()
        except (TO._Hang, UcError, MemoryError):          # MemoryError: a negative-size _MALLOC
            del ret[n0:]
            ret.append('hang')
            break
        finally:
            o.draw_limit = None
        if o.uc.reg_read(TO._PC) != TO._SENT:
            del ret[n0:]
            ret.append('hang')
            break
    if 'hang' in ret:
        return {'ret': ret}
    return _out(o, g, fp, mem, before, ret)


def _call_stack(o, name, regs, stack_args, max_ins):
    """A call with arguments past x7 on the stack (8 bytes each); returns x0."""
    from unicorn.arm64_const import (UC_ARM64_REG_PC, UC_ARM64_REG_SP, UC_ARM64_REG_X0, UC_ARM64_REG_X30,
                                     UC_ARM64_REG_TPIDR_EL0)
    from arm_harness import ARG_REGS, RET_SENTINEL, STACK, STACK_SZ
    addr = o.syms[name]
    o.target = addr
    o.calls = []
    sp = STACK + STACK_SZ - 0x1000
    for k, v in enumerate(stack_args):
        o.w64(sp + 8 * k, v & 0xFFFFFFFFFFFFFFFF)
    uc = o.uc
    uc.reg_write(UC_ARM64_REG_SP, sp)
    for rg, v in zip(ARG_REGS, regs):
        uc.reg_write(rg, v & 0xFFFFFFFFFFFFFFFF)
    uc.reg_write(UC_ARM64_REG_X30, RET_SENTINEL)
    uc.reg_write(UC_ARM64_REG_TPIDR_EL0, STACK)
    uc.emu_start(addr, RET_SENTINEL, count=max_ins)
    if uc.reg_read(UC_ARM64_REG_PC) != RET_SENTINEL:
        raise TO._Hang()
    return uc.reg_read(UC_ARM64_REG_X0)


def _call_sret(o, sym, x8, *args, max_ins=1_000_000):
    """A call returning a struct through x8."""
    from unicorn.arm64_const import UC_ARM64_REG_X8
    o.uc.reg_write(UC_ARM64_REG_X8, x8)
    return o.call(o.syms[sym], *args, max_ins=max_ins)


def _common_op(o, op, g, gc, max_ins):
    """Ops every drawing family shares: user slots, colour, frame counter."""
    k, a = op[0], op[1:]
    if k == 'umsg':
        call = o.syms[TSYM['setmessage']]
        o.call(call, gc, a[0], o.put_scratch(bytes.fromhex(a[1])) if a[1] is not None else 0, max_ins=max_ins)
    elif k == 'uval':
        o.call(o.syms[TSYM['setvalue']], gc, a[0], a[1], max_ins=max_ins)
    elif k == 'umem':
        o.call(o.syms[TSYM['setmember']], gc, gc + T.GC_MEMBERS + a[0] * T.MEMBER_SIZE, max_ins=max_ins)
    elif k == 'uanim':
        o.call(o.syms[LSYM['setanim']], gc, a[0], a[1], max_ins=max_ins)
    elif k == 'frame':
        o.w32(gc + D.GC_FRAME, a[0])
    elif k == 'colour':
        o.w32(gc + D.GC_COLOUR, a[0])
    elif k == 'w32':
        o.w32(a[0], a[1])
    elif k == 'w8':
        o.w8(a[0], a[1])
    else:
        return False, None
    return True, None


def layout_op(o, op, g, gc, max_ins):
    if True:
        done, v = _common_op(o, op, g, gc, max_ins)
        if done:
            return v
        k, a = op[0], op[1:]
        call = lambda name, *args: o.call(o.syms[LSYM[name]], *args, max_ins=max_ins)  # noqa: E731
        if k == 'draw':
            call('draw', gc, g, *a)
        elif k == 'draw3':
            call('draw3', gc, *a)
        elif k == 'list':
            call('list', gc, *a)
        elif k == 'cursor':
            call('cursor', gc, g, *a)
        elif k == 'param':
            return o.s32(call('param', gc, *a))
        elif k == 'lparam':
            buf = o.alloc(64)
            _call_sret(o, LSYM['lparam'], buf, gc, a[0], max_ins=max_ins)
            return [o.r32(buf + 4 * i, True) for i in range(9)]
        elif k == 'menubg':
            call('menubg', gc, g)
        else:
            raise ValueError(k)
        return None


def arm_layout(o, case):
    return _run_ops(o, case, lambda op, g, gc, max_ins: layout_op(o, op, g, gc, max_ins))


# ================================================================== the synthetic world ===
WORDS = [b'Bartz', b'Sol', 'ディアナ'.encode(), b'Glaive', 'éclair'.encode(), b'Fire', b'Potion',
         b'Knight', b'Hi-Potion', b'X', b'', 'ファイア'.encode(), b'Lv', b'/', b'MAX']


def _cut_utf8(b: bytes, n: int) -> bytes:
    """*b* cut to at most *n* bytes at a character boundary: a string ending in a truncated
    sequence makes ``GetUTF8Char`` read past its NUL (what follows depends on the memory
    layout, which differs between the two sides)."""
    b = b[:n]
    k = len(b)
    while k > 0 and b[k - 1] & 0xc0 == 0x80:
        k -= 1
    if k > 0 and b[k - 1] >= 0xc0:
        lead = b[k - 1]
        need = 2 if lead < 0xe0 else 3 if lead < 0xf0 else 4
        if len(b) - (k - 1) < need:
            return b[:k - 1]
    return b


def _word(r):
    return r.choice(WORDS) if r.random() < 0.7 else _cut_utf8(TO.rand_text(r, r.choice((1, 2))).replace(b'\0', b''), 24)


def build_world(r, members=8):
    """A GameClass with members, the party table, items, jobs, abilities, magic, the level
    table, the system messages and the user slots; returns (Mem, Pool)."""
    mem = M.Mem()
    gc = M.GC_BASE
    img = mem.map(gc, M.GC_SIZE)
    pool = M.Pool(mem, M.TABLE_BASE, 0x80000)

    def w32(off, v):
        struct.pack_into('<I', img, off, v & 0xffffffff)

    def w64(off, v):
        struct.pack_into('<Q', img, off, v)

    def s16(a, v):
        mem.w16(a, v)
    # system messages
    n_sys = 0x200
    sysmes = pool.alloc(8 * n_sys)
    for k in range(n_sys):
        mem.w64(sysmes + 8 * k, pool.cstr(_word(r) if r.random() < 0.8 else _tagged(r)))
    w64(T.GC_SYSMES, sysmes)
    # jobs
    jobs = pool.alloc(0x98 * 24)
    for j in range(24):
        a = jobs + 0x98 * j
        mem.w64(a, pool.cstr(_word(r)))
        for lv in range(21):
            s16(a + 0x2c + 2 * lv, r.choice((0, 10, 99, 300, 9999, r.randint(-500, 30000))))
        mem.w8(a + 0x91, r.choice((0, 1, 1, 1, 3, 2)))
    w64(T.GC_JOBS, jobs)
    for off, stride, n in ((T.GC_MAGIC, 0x58, 32), (T.GC_CMD_ABIL, 0x30, 32), (T.GC_PAS_ABIL, 0x30, 32)):
        t = pool.alloc(stride * n)
        for k in range(n):
            mem.w64(t + stride * k, pool.cstr(_word(r)))
        w64(off, t)
    lv = pool.alloc(9 * 128 + 16)
    for k in range(9 * 128 + 16):
        mem.w8(lv + k, r.getrandbits(8))
    w64(T.GC_LEVELS, lv)
    # members
    for k in range(members):
        b = T.GC_MEMBERS + k * T.MEMBER_SIZE
        nm = _cut_utf8(_word(r), 15)
        img[b:b + len(nm)] = nm
        img[b + 0x34] = r.randrange(24)
        img[b + 0x114] = r.choice((0, 1, 9, 49, 97, 98, 99, 0x62, 0x63, r.randrange(256)))
        for off in (0x38, 0x118, 0x11c, 0xc0, 0x1f0, 0x1f4, 0x1f8, 0x20c) + tuple(range(0x1f0, 0x230, 4)):
            w32(b + off, r.choice((0, 1, 99, 100, 101, 999, 9999, 99999, -1, r.randint(-1000, 200000))))
        for j in range(24):
            img[b + 0xc4 + j] = r.choice((0, 1, 5, 19, 20, 21, 0x80, r.randrange(256))) & 0xff
            img[b + 0xd8 + j] = r.choice((0, 1, 6, 20, 25, r.randrange(256))) & 0xff
            struct.pack_into('<h', img, b + 0xec + 2 * j, r.choice((0, 5, 299, -1, r.randint(-2000, 30000))))
        img[b + 0xbc] = r.getrandbits(8)
        img[b + 0xc5] = r.choice((0, 19, 20, 21, 100))
    side = r.choice((0, 1))
    w32(T.GC_PARTY_SIDE, side)
    for k in range(8):
        w32(T.GC_PARTY + side * 0x20 + 4 * k, r.randrange(members))
    # items: names only
    for k in range(r.choice((4, 16, 40))):
        i = r.randrange(T.ITEM_COUNT)
        w64(T.GC_ITEMS + i * T.ITEM_SIZE, pool.cstr(_word(r)))
    for k in range(16):
        w32(T.GC_INTS + 4 * k, r.choice((0, 1, 7, 13, 99, 199, -1, -9, r.randint(-9, 199))))
        if r.random() < 0.7:
            w64(T.GC_STRS + 8 * k, pool.cstr(_word(r)))
    w32(T.GC_WIDTH, r.choice((40, 80, 120, 200, 300, 600)))
    w32(D.GC_COLOUR, TO._colour(r))
    w32(D.GC_LANG, r.choice((0, 1, 2, 3, 5)))
    w32(D.GC_FRAME, r.choice((0, 7, 8, 15, 16, 0x7fffffff, 0x80000000, 0xfffffff3, r.getrandbits(32))))
    return mem, pool


#: kind-5 fields that read the job from int slot 0 (a screen fills that slot with anything)
SLOT_JOB_FIELDS = (0xa, 0xb, 0xc, 0xe, 0x12, 0x22)


def add_layout_world(r, mem, pool, n_rec=None, screen=False):
    """``layout.dat`` records, the texture manager, the system sprite data and controller, the
    animation slots, item types for the icons, the counters."""
    gc = M.GC_BASE

    def w32(off, v):
        mem.w32(gc + off, v)

    def w64(off, v):
        mem.w64(gc + off, v)
    n = n_rec if n_rec is not None else r.choice((4, 16, 40))
    lay = pool.alloc(2 + 14 * n + 64)
    mem.write(lay, n.to_bytes(2, 'big'))
    for i in range(n):
        if screen:                                       # (a screen reads any record: keep them sane)
            kind = r.choice((1, 1, 1, 2, 3, 4, 4, 5, 5, 5, 6, 7, 8, 8, 9, 10, 12, 13, 1, 4, 5, 8, 0, 11))
        else:
            kind = r.choice((1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 1, 4, 5, 8, 0, 14))
        fields5 = [f for f in range(-1, 0x25) if not (screen and f in SLOT_JOB_FIELDS)]
        param = {1: r.randrange(0x200 if screen else 0x100), 2: r.choice((0, 1, 2, 3, 5)), 4: r.randrange(16),
                 5: r.choice(fields5), 6: r.randrange(8), 7: r.randrange(16), 8: r.randrange(16),
                 9: r.choice((0, 1, 2, 3, 4, 5, -1)), 10: r.randrange(16), 11: r.randrange(16),
                 12: r.randrange(26), 13: r.randrange(4)}.get(
            kind, r.randrange(0x200) if screen else r.randrange(0x10000) - 0x8000)
        x = r.choice((0, 10, 320, 600, 0x8000, 0xffff, r.randrange(0x10000)))
        y = r.choice((0, 20, 192, 380, -5, -0x8000, r.randrange(0x10000) - 0x8000))
        w = r.choice((0, 1, 31, 100, 300, 0x8001, r.randrange(0x10000)))
        h = r.choice((0, 1, 17, 24, 100, -3, -0x8000, r.randrange(0x10000) - 0x8000))
        flags = r.choice((0, 2, 4, 0x10, 0x20, 0x12, 0x24, 0x40, 0x42, 0x80, 0x9, r.getrandbits(8)))
        if kind in (1, 4, 5, 8, 12) and flags & 0x40 and r.random() < 0.7:
            w = r.choice((100, 200, 300, 600))
        rec = (bytes([kind]) + (param & 0xffff).to_bytes(2, 'big') + (x & 0xffff).to_bytes(2, 'big')
               + (y & 0xffff).to_bytes(2, 'big') + bytes([r.getrandbits(8), r.getrandbits(8)])
               + (w & 0xffff).to_bytes(2, 'big') + (h & 0xffff).to_bytes(2, 'big') + bytes([flags]))
        mem.write(lay + 2 + 14 * i, rec)
    w64(D.GC_LAYOUT, lay)
    ntex = r.choice((0, 2, 4, 8))
    texs = pool.alloc(D.TEX_SIZE * max(1, ntex))
    w64(D.GC_TEXMAN, texs)
    w32(D.GC_TEXMAN + 8, ntex)
    anmdata = pool.alloc(0x100)
    ctrl = pool.alloc(0x100)
    mem.w64(ctrl + 0x28, pool.alloc(0x40))
    w64(D.GC_ANMDATA, anmdata)
    w64(D.GC_ANMCTRL, ctrl)
    for k in range(8):
        if r.random() < 0.8:
            w64(T.GC_ANIMS + 8 * k, pool.alloc(0x100))
    for k in range(16):                                 # int slots: also item numbers (< 0x280)
        mem.w32(gc + T.GC_INTS + 4 * k, r.choice((0, 1, 2, 7, 13, 99, 0x27f, -1, 59, 3600, 359999, 360000,
                                                  0x3fffff, r.randrange(0x280))))
    for i in range(T.ITEM_COUNT):
        if r.random() < 0.1:
            mem.w64(gc + T.GC_ITEMS + i * T.ITEM_SIZE, pool.cstr(_word(r)))
        mem.w8(gc + T.GC_ITEMS + i * T.ITEM_SIZE + 0x10, r.choice((0, 3, 0x18, 0x19, r.randrange(26))))
        if not mem.u64(gc + T.GC_ITEMS + i * T.ITEM_SIZE):
            mem.w64(gc + T.GC_ITEMS + i * T.ITEM_SIZE, pool.cstr(b''))
    for k in range(26):
        mem.w32(gc + D.GC_COUNTERS + 4 * k, r.choice((0, 1, 99, 9999, -1, r.randint(-10 ** 6, 10 ** 6))))
    return lay, n


def _tag_name(r):
    t = r.choice(T.TAGS)
    if r.random() < 0.08:
        return r.choice(('xx', 'chx', 'TMP', 'ch'))
    return t


#: tags whose number may come from an inner tag (its value is −9..199 or a name): they index
#: the GameClass image, never a table past its end
NESTABLE = ('tmp', 'cha', 'par', 'blv', 'bsv', 'usv', 'usm')


def _tag(r, depth=0):
    """A tag body: name + number, a nested tag for the number, or junk."""
    name = _tag_name(r)
    if depth == 0 and r.random() < 0.15 and name in NESTABLE:
        return name + '<' + _tag(r, depth + 1).replace('<', '').replace('>', '') + '>'
    lim = {'cha': 8, 'par': 8, 'ite': 0x27f, 'job': 23, 'abc': 31, 'abp': 31, 'mag': 31,
           'usv': 15, 'usm': 15}.get(name, 999)
    n = r.randint(0, lim) if r.random() < 0.9 else r.choice((0, 1, 7))
    form = r.random()
    if name == 'ite' and r.random() < 0.6:
        n = r.choice((0, 1, 2, 3)) if r.random() < 0.3 else n
    if form < 0.85:
        return f'{name}{n}'
    if form < 0.92:
        return f'{name}x{n}'                            # digits after a junk byte: ATOI 0
    return f'q{name}{n}'                                # the name not at the start


def _tagged(r):
    parts = []
    for _ in range(r.choice((1, 2, 3, 5))):
        k = r.random()
        if k < 0.45:
            parts.append(_word(r))
        elif k < 0.85:
            parts.append(b'<' + _tag(r).encode() + b'>')
        elif k < 0.9:
            parts.append(b'\n')
        else:
            parts.append(r.choice((b'<', b'>', b'<<', b'a>b')))
    return b''.join(parts)


def _safe_tagged(r):
    """Tagged text the original survives: every tag closed, item numbers in range."""
    s = _tagged(r)
    depth = 0
    for c in s:
        if c == 0x3c:
            depth += 1
        elif c == 0x3e:
            depth -= 1
    while depth > 0:
        s += b'>'
        depth -= 1
    return s


def gen_token(r):
    st = TO._text_state(r)
    st.pop('gc', None)
    mem, pool = build_world(r)
    st['world'] = M.encode(mem)
    st['syn'] = {'ref': r.getrandbits(16), 'bsc': r.getrandbits(16)}
    ops = [['sync', 1]] if r.random() < 0.5 else []
    for _ in range(r.choice((2, 4, 8, 12))):
        k = r.random()
        if k < 0.2:
            ops.append(['oneline', _safe_tagged(r).hex()])
        elif k < 0.27:
            s = _safe_tagged(r)
            ops.append(['line', s.hex(), r.choice((0, 0, 1, len(s)))])
        elif k < 0.34:
            s = _safe_tagged(r)
            ops.append(['parse', s.hex(), r.choice((0, 0, 1, len(s), len(s) + 1))])
        elif k < 0.4:
            body = _tag(r).encode()
            ops.append(['words', (b'<' + body + b'>').hex(), 1])
        elif k < 0.46:
            ops.append(['regular', _tag(r).replace('<', '').replace('>', '').encode().hex()])
        elif k < 0.5:
            ops.append(['totype', (_word(r) + _tag_name(r).encode() + _word(r)).hex()])
        elif k < 0.55:
            s = _tagged(r)
            ops.append(['tagend', s.hex(), r.choice((0, 1, 2, len(s)))])
        elif k < 0.62:
            kind = r.choice((-1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 99))
            lim = {1: 7, 2: 7, 3: 0x27f, 4: 23, 5: 31, 6: 31, 7: 31, 10: 15, 11: 15}.get(kind, 99)
            ops.append(['name', kind, r.randint(0, lim)])
        elif k < 0.75:
            if r.random() < 0.3:
                ops.append(['setmember', r.randrange(8)])
            if r.random() < 0.2:
                ops.append(['setvalue', 0, r.choice((0, 1, 5, 23, r.randrange(24)))])
            ops.append(['member', r.choice(list(range(-1, 0x25)))])
        elif k < 0.8:
            ops.append(['sysmes', r.randrange(0x100)])
        elif k < 0.84:
            ops.append(['atoi', r.choice((b'0', b'12', b'007x', b'x1', b'', b'2147483647', b'99999999999',
                                          b'-5')).hex()])
        elif k < 0.9:
            s = TO.rand_text(r, r.choice((1, 2, 3)))[:0x60].replace(b'\0', b'')
            ops.append([r.choice(('count', 'split', 'remove')), s.hex()])
        else:
            ops.append(['change', TO.rand_text(r).replace(b'\0', b'').hex(),
                        r.choice((0x20, 0x41, 0x2d, 0x0a, 0x81, r.randrange(256))), r.randrange(1, 256)])
    if r.random() < 0.5:
        ops.insert(0, ['setmember', r.randrange(8)])
    elif r.random() < 0.1:
        ops.insert(0, ['nomember'])
    return {'case': 'token', 'state': st, 'args': {'ops': ops}}


def edge_token_member(r):
    """``GetUserMemberString`` on members set up for every branch: job levels below, at and past
    the cap and the job's maximum, a job without the flag (the job-1 exception both ways),
    levels around 0x61, the 0x1f8 word around 100; the value slot naming other jobs."""
    case = gen_token(r)
    mem = M.decode(case['state']['world'])
    gc = M.GC_BASE
    jobs = mem.u64(gc + T.GC_JOBS)
    for j, flag in ((1, 0), (2, 1), (3, 0), (4, 1)):
        mem.w8(jobs + j * 0x98 + 0x91, flag)
    setups = [(2, 5, 6, 0, 0, 10, 0, 50), (2, 20, 25, 0, 0, 0x61, 99, 99), (2, 5, 5, 0, 0, 0x62, 100, 100),
              (1, 5, 6, 1, 20, 0x63, 101, 250), (1, 5, 6, 1, 19, 0, 0, -5), (3, 1, 2, 0, 0, 1, 1, 1),
              (1, 5, 6, 0, 25, 98, 200, 0), (4, 19, 20, 1, 21, 0xff, -1, 7)]
    for m, (job, jl, jm, bc, c5, lv, w1f8, w20c) in enumerate(setups):
        b = gc + T.GC_MEMBERS + m * T.MEMBER_SIZE
        mem.w8(b + 0x34, job)
        mem.w8(b + 0xc4 + job, jl)
        mem.w8(b + 0xd8 + job, jm)
        mem.w8(b + 0xbc, bc)
        mem.w8(b + 0xc5, c5)
        mem.w8(b + 0x114, lv)
        mem.w32(b + 0x1f8, w1f8)
        mem.w32(b + 0x20c, w20c)
    case['state']['world'] = M.encode(mem)
    ops = []
    for m in range(8):
        ops += [['setmember', m]] + [['member', k] for k in range(0x24)]
    for v in (1, 2, 3, 4):
        ops += [['setvalue', 0, v]] + [['member', k] for k in (10, 11, 12, 14, 18, 34)]
    ops += [['parse2', _safe_tagged(r).hex()], ['parse2', b'a\nb<cha1>\n'.hex()]]
    case['args']['ops'] = ops
    return case


def gen_layout(r):
    st = TO._text_state(r)
    st.pop('gc', None)
    mem, pool = build_world(r)
    lay, n = add_layout_world(r, mem, pool)
    st['world'] = M.encode(mem)
    st['syn'] = {'ref': r.getrandbits(16), 'bsc': r.getrandbits(16)}
    body = []
    for _ in range(r.choice((1, 2, 4, 8))):
        k = r.random()
        rec = r.choice((r.randrange(n), r.randrange(n), -1, n, n + 1))
        if k < 0.45:
            body.append(['draw', rec, r.choice((0, 0, 8, -16, 100)), r.choice((0, 0, 12, -24, 50))])
        elif k < 0.5:
            body.append(['draw3', rec, r.choice((0, 5)), r.choice((0, 7))])
        elif k < 0.58:
            a = r.randrange(n)
            body.append(['list', a, r.choice((a, a + 2, a - 1, n - 1)), r.choice((0, 4)), r.choice((0, -4))])
        elif k < 0.64:
            body.append(['cursor', r.choice((0, 1, 2, 3, 4, 5, -1)), r.randint(-50, 650), r.randint(-50, 400)])
        elif k < 0.72:
            body.append(['param', rec, r.choice((0, 1, 2, 3, 4, 5, 6, 7, 8, 9, -1))])
        elif k < 0.76:
            body.append(['lparam', rec])
        elif k < 0.8:
            body.append(['menubg'])
        elif k < 0.86:
            body.append(['umsg', r.randrange(16), r.choice((_word(r).hex(), None))])
        elif k < 0.9:
            body.append(['uval', r.randrange(16), r.choice((0, 1, 5, 0x27f, 359999, -1))])
        elif k < 0.95:
            body.append(['umem', r.randrange(8)])
        else:
            body.append(['frame', r.getrandbits(32)])
    ops = [['umem', r.randrange(8)]] if r.random() < 0.7 else []
    ops += list(body)
    for _ in range(r.choice((1, 1, 2))):
        ops.append(['sync', 1])
        ops += [list(op) for op in body]
    return {'case': 'layout', 'state': st, 'args': {'ops': ops}}


def edge_layout(r):
    """Every field of ``GetLayoutDataParam`` on every record, every cursor kind on frames around
    the blink and the bob, each record drawn with and without a member set."""
    case = gen_layout(r)
    mem = M.decode(case['state']['world'])
    n = mem.u8(mem.u64(M.GC_BASE + D.GC_LAYOUT)) << 8 | mem.u8(mem.u64(M.GC_BASE + D.GC_LAYOUT) + 1)
    ops = [['param', rec, k] for rec in (-1, 0, n - 1, n) for k in range(-1, 10)]
    for f in (0, 3, 8, 15, 0x80000005, 0xfffffff1):
        ops.append(['frame', f])
        ops += [['cursor', k, 100, 50] for k in range(-1, 6)]
    ops += [['lparam', rec] for rec in (-1, 0, n - 1, n)]
    ops += [['draw', rec, 0, 0] for rec in range(n)] + [['umem', 3]] + [['draw', rec, 4, 4] for rec in range(n)]
    case['args']['ops'] = ops + [['sync', 1]] + [list(op) for op in ops if op[0] == 'draw']
    return case


def add_menu_world(r, mem, pool):
    """MenuClass words, its anim controllers and touch widgets; member equipment, abilities
    and stats for the status / ability pieces; item flags, passive / command abilities with
    their bytes, map names, money, play time."""
    gc = M.GC_BASE
    mc = gc + S.MENU
    m = mem
    for off in range(0, 0x8a4, 4):                      # the MenuClass words: small numbers mostly
        m.w32(mc + off, r.choice((0, 0, 0, 1, 2, 3, r.randrange(10), r.getrandbits(32))))
    m.w32(mc + S.MN_PHASE, r.choice((0, 1, 2, 3)))
    m.w32(mc + S.MN_PHASE_T, r.choice((0, 1, 3, 5, 6, 9)))
    m.w32(mc + S.MN_MODE, r.choice(tuple(range(18))))
    m.w32(mc + S.MN_FRAME, r.getrandbits(32))
    m.w32(mc + S.MN_ENABLED, r.getrandbits(32))
    m.w32(mc + S.MN_CURSOR, r.randrange(10))
    m.w32(mc + S.MN_SEL_MEMBER, r.randrange(8))
    m.w32(mc + S.MN_STATE, r.choice((0, 0, 1, 2)))
    m.w32(mc + S.MN_STATUS_PAGE, r.choice((0, 1, 2)))
    for k in range(8):
        m.w32(mc + S.MN_ANIM_OF + 4 * k, r.randrange(24))
    for k in range(24):
        c = pool.alloc(0x100)
        m.w64(c + 0x28, pool.alloc(0x40))
        for off in (0x68, 0x6c, 0x70):
            m.wf32(c + off, r.choice((1.0, 0.5, 2.0, -1.0)))
        m.w64(mc + S.MN_ANIMS + 8 * k, c)
    for k in range(S.N_WIDGETS):
        w = mc + S.MN_WIDGETS + k * S.W_SIZE
        if r.random() < 0.5:
            m.w32(w, 0)
            continue
        wid = r.choice((0x186, 0x143, 0x142, r.randrange(1, 0x230), r.randrange(1, 0x230)))
        m.w32(w, wid)
        for j, v in enumerate((r.randint(0, 600), r.randint(0, 380), r.randint(0, 300), r.randint(-3, 80))):
            m.w32(w + 4 + 4 * j, v)
        m.w32(w + 0x14, r.getrandbits(4))
    m.w32(mc + S.MN_PRESS, r.choice((0, 0x186, r.randrange(1, 0x230))))
    m.w32(mc + S.MN_SLIDE_X, r.choice((0, 0, -40, 120)))
    for off, v in ((S.L_SCROLL, r.choice((0, 10, 44, 100, -5))), (S.L_ROWS, r.choice((0, 3, 8, 20))),
                   (S.L_REC, r.randrange(0x230)), (S.L_TOP, r.choice((0, 40, 60))),
                   (S.L_ROW_H, r.choice((0, 24, 44))), (S.L_VIEW_H, r.choice((0, 200, 300))),
                   (S.L_ID_STEP, r.choice((0, 1, 2))), (S.L_FLAGS, r.getrandbits(32))):
        m.w32(mc + off, v)
    m.w8(mc + 0xc02, r.getrandbits(8))
    for off in (0xc10, 0xc18, 0xc20):
        m.w64(mc + off, 0)
    # members: equipment, abilities, stats
    for k in range(8):
        b = gc + T.GC_MEMBERS + k * T.MEMBER_SIZE
        m.w8(b + 0x30, k)
        for j in range(5):
            m.w16(b + 0x4e + 2 * j, r.choice((0, 0, 1, r.randrange(T.ITEM_COUNT))))
        m.w32(b + 0x58, r.getrandbits(5))
        m.w8(b + 0x12c, r.getrandbits(8))
        n1 = r.choice((0, 1, 3, 4, 6))
        m.w16(b + 0x2f4, n1)
        for j in range(n1):
            m.w16(b + 0x2f6 + 2 * j, r.randrange(32))
        n2 = r.choice((0, 1, 2, 4))
        m.w16(b + 0x302, n2)
        for j in range(n2):
            m.w16(b + 0x304 + 2 * j, r.choice((0, -1, r.randrange(1, 32))))
        n3 = r.choice((0, 1, 3, 6))
        m.w16(b + 0x412, n3)
        for j in range(n3):
            m.w16(b + 0x414 + 2 * j, r.randrange(32))
        m.w32(b + 0x120, r.choice((0, 1, 4, 0x45, 0x80000000, r.getrandbits(8))))
        m.w32(b + 0x134, r.choice((0, 1)))
        for j in range(8):
            m.w32(b + 0x1d4 + 4 * j, r.choice((0, 10, 99, r.randint(0, 255))))
    for i in range(T.ITEM_COUNT):
        m.w16(gc + T.GC_ITEMS + i * T.ITEM_SIZE + 0x26, r.getrandbits(3))
    pas = mem.u64(gc + T.GC_PAS_ABIL)
    for k in range(32):
        m.w8(pas + 0x30 * k + 0x10, r.choice((1, 1, 2, 3)))
        m.w8(pas + 0x30 * k + 0x24, r.getrandbits(3))
        m.w8(pas + 0x30 * k + 0x2a, r.getrandbits(2))
    jobs = mem.u64(gc + T.GC_JOBS)
    for j in range(24):
        m.w32(jobs + 0x98 * j + 0x18, r.choice((0, 1, 50, 999, r.randint(-5, 9999))))
    n_maps = r.choice((0, 1, 4, 12))
    names = pool.alloc(8 * max(1, n_maps))
    for k in range(n_maps):
        m.w64(names + 8 * k, pool.cstr(_word(r) if r.random() < 0.7 else b'A long map name over there'))
    m.w64(gc + S.GC_MAPNAMES, names)
    m.w32(gc + S.GC_MAPCOUNT, n_maps)
    m.w32(gc + S.GC_MAP, r.choice((0, 1, 3, 11, 12, -1)))
    side = r.choice((0, 1))
    m.w32(gc + S.GC_MONEY_SIDE, side)
    m.w32(gc + S.GC_MONEY + 4 * side, r.choice((0, 5, 999999, 9999999, -1)))
    m.w64(gc + S.GC_PLAYTIME, r.choice((0, 999, 1000, 59999, 3600000, 359999999, 360000000,
                                        (1 << 64) - 1500, r.getrandbits(40))))
    for k in range(8):                                  # the party table: a few empty slots
        if r.random() < 0.2:
            m.w32(gc + T.GC_PARTY + 0x20 * mem.s32(gc + T.GC_PARTY_SIDE) + 4 * k, 0xffffffff)


def gen_screen(r):
    st = TO._text_state(r)
    st.pop('gc', None)
    st['gfx'] = TO._field_gfx(r)
    mem, pool = build_world(r)
    add_layout_world(r, mem, pool, n_rec=0x230, screen=True)
    add_menu_world(r, mem, pool)
    st['world'] = M.encode(mem)
    st['syn'] = {'ref': r.getrandbits(16), 'bsc': r.getrandbits(16), 'save': r.getrandbits(1),
                 'tele': r.getrandbits(1)}
    st['globals'] = {'g_ActivePartyCount': [4, r.choice((0, 1, 3, 5, 8, 9))], 'g_IsE3Mode': [1, r.choice((0, 0, 1))]}
    gc = M.GC_BASE
    members = [gc + T.GC_MEMBERS + k * T.MEMBER_SIZE for k in range(8)]
    pas = mem.u64(gc + T.GC_PAS_ABIL)
    body = []
    for _ in range(r.choice((1, 2, 3))):
        k = r.random()
        if k < 0.16:
            body.append(['status', r.choice(members), r.randrange(8)])
        elif k < 0.3:
            body.append(['main', r.choice((0, 0, 7, 9, 3))])
        elif k < 0.38:
            body.append(['widget'])
        elif k < 0.44:
            body.append(['lr', r.randrange(0x230), r.choice((0, 1))])
        elif k < 0.48:
            body.append(['edge5', r.randint(-10, 600), r.randint(-10, 380), r.randint(0, 200), r.randint(0, 100),
                         r.choice((0, 1))])
        elif k < 0.5:
            body.append(['edge1', r.randrange(0x230)])
        elif k < 0.53:
            body.append(['flat5', r.randint(0, 600), r.randint(0, 380), r.randint(0, 200), r.randint(0, 100),
                         r.choice((0, 1))])
        elif k < 0.55:
            body.append(['flat2', r.randrange(0x230), r.choice((0, 1))])
        elif k < 0.6:
            body.append(['scroll'])
        elif k < 0.63:
            body.append(['manim', r.randrange(24), r.randint(-50, 600), r.randint(-50, 380)])
        elif k < 0.68:
            body.append(['icons'])
        elif k < 0.74:
            body.append(['abdata', r.choice((0, pas + 0x30 * r.randrange(32))), r.randint(0, 600),
                         r.randint(0, 380), TO._colour(r), r.choice((0x11, 0x12, 9, 0))])
        elif k < 0.86:
            body.append(['abwin', r.choice(members), r.randint(0, 300), r.randint(0, 300), r.choice((-1, 0, 1, 2, 5)),
                         r.choice((0, 1)), r.choice((0, 1, 1)), r.choice((0, 1))])
        elif k < 0.92:
            body.append(['minfo', r.choice(members), r.choice((0, mem.u64(gc + S.MENU + S.MN_ANIMS + 8 * r.randrange(24)))),
                         r.randint(0, 300), r.randint(0, 300), r.choice((0, 1, 2))])
        else:
            body.append([r.choice(('minfosub', 'minfosub2')), r.choice(members),
                         mem.u64(gc + S.MENU + S.MN_ANIMS + 8 * r.randrange(24)), r.randint(0, 300), r.randint(0, 300)])
    ops = list(body)
    for _ in range(r.choice((1, 1, 2))):
        ops.append(['sync', 1])
        ops += [list(op) for op in body]
    return {'case': 'screen', 'state': st, 'args': {'ops': ops}}


def edge_screen(r):
    """Members set up for every member-panel branch (master or not at job level 19 / 20, KO,
    low HP, every status icon, a job without its flag), each panel in every mode; the L / R
    arrows with one and many members; the list scrolled to each end; both status pages."""
    case = gen_screen(r)
    mem = M.decode(case['state']['world'])
    gc = M.GC_BASE
    mc = gc + S.MENU
    jobs = mem.u64(gc + T.GC_JOBS)
    setups = [  # (job, flag, master byte, job level, hp, max hp, status)
        (1, 1, 1, 20, 50, 100, 0x7f), (2, 1, 1, 19, 0, 100, 0), (3, 0, 0, 20, 12, 100, 0x15),
        (4, 1, 3, 25, 13, 100, 0x2a), (5, 1, 0, 0, 1, 8, 0x80), (6, 0, 1, 21, 9, 80, 1), (7, 1, 1, 20, 5, -40, 0x40),
        (8, 1, 0, 19, 100, 100, 0xffffffff)]
    members = []
    for k, (job, flag, mb, jl, hp, mhp, st) in enumerate(setups):
        b = gc + T.GC_MEMBERS + k * T.MEMBER_SIZE
        mem.w8(jobs + job * 0x98 + 0x91, flag)
        mem.w8(b + 0x34, job)
        mem.w8(b + 0xbc, mb)
        mem.w8(b + 0xc4 + job, jl)
        mem.w8(b + 0xd8 + job, r.choice((0x14, 3)))
        mem.w32(b + 0x118, hp)
        mem.w32(b + 0x1f0, mhp)
        mem.w32(b + 0x120, st)
        mem.w16(b + 0x4e, 1 + k % 4)                     # weapons whose flags take every value
        mem.w16(b + 0x50, 1 + (k + 1) % 4)
        mem.w32(b + 0x58, (0, 0, 1, 2)[k % 4])
        mem.w8(b + 0x12c, 2 * (k >> 2 & 1))
        members.append(b)
    for i in range(1, 5):
        mem.w16(gc + T.GC_ITEMS + i * T.ITEM_SIZE + 0x26, i - 1)
    side = mem.s32(gc + T.GC_PARTY_SIDE)
    for k in range(8):
        mem.w32(gc + T.GC_PARTY + side * 0x20 + 4 * k, k)
    mem.w32(mc + S.L_ROW_H, 24)
    mem.w32(mc + S.L_ROWS, 20)
    mem.w32(mc + S.L_VIEW_H, 200)
    lay = mem.u64(gc + D.GC_LAYOUT)
    for i in range(0x230):                              # no item icons: the panels fill the int slots
        if mem.u8(lay + 2 + 14 * i) == 11:
            mem.w8(lay + 2 + 14 * i, 8)
    case['state']['world'] = M.encode(mem)
    ctrl = mem.u64(mc + S.MN_ANIMS)
    ops = []
    for p in members:
        for mode in (0, 1, 2):
            ops.append(['minfo', p, r.choice((0, ctrl)), 40, 60, mode])
        ops += [['minfosub', p, ctrl, 20, 30], ['minfosub2', p, ctrl, 300, 200]]
        for page in (0, 1):
            ops += [['w32', mc + S.MN_STATUS_PAGE, page], ['status', p, r.randrange(8)]]
    for scroll in (0, 1, 100, 280, 281, 500):
        ops += [['w32', mc + S.L_SCROLL, scroll], ['w8', mc + 0xc02, scroll & 1], ['scroll'],
                ['frame', scroll * 4], ['lr', r.randrange(0x230), scroll & 1]]
    pid = gc + T.GC_PARTY + side * 0x20
    ops += [['w32', pid + 4 * k, 0xffffffff] for k in range(1, 8)]
    ops += [['lr', 5, 0], ['lr', 5, 1], ['icons']]
    case['args']['ops'] = ops
    return case


def screen_op(o, op, g, gc, max_ins):
    done, v = _common_op(o, op, g, gc, max_ins)
    if done:
        return v
    k, a = op[0], op[1:]
    mc = gc + S.MENU
    sym = o.syms[SSYM[k]]

    def call(*args):
        return o.call(sym, *args, max_ins=max_ins)
    if k == 'status':
        call(mc, g, a[0], a[1])
    elif k == 'main':
        call(mc, g, a[0])
    elif k in ('widget', 'scroll', 'icons'):
        call(mc, g)
    elif k in ('lr', 'edge5', 'edge1', 'flat5', 'flat2'):
        call(mc, *a)
    elif k == 'manim':
        call(mc, *a)
    elif k == 'abdata':
        call(mc, g, *a)
    elif k == 'abwin':
        # the last bool goes on the stack
        return o.s32(_call_stack(o, SSYM[k], [mc, g, a[0], a[1], a[2], a[3], a[4], a[5]], [a[6]], max_ins))
    elif k in ('minfo', 'minfosub', 'minfosub2'):
        call(gc, *a)
    else:
        raise ValueError(k)
    return None


def arm_screen(o, case):
    return _run_ops(o, case, lambda op, g, gc, max_ins: screen_op(o, op, g, gc, max_ins))



# ------------------------------------------------------------------ the Item / Magic / Equip screens ---
LABELS = [b'OK', b'Cancel', b'All', 'すべて'.encode(), b'', b'Use']


def build_widget(r, mem, pool, vt, n=None, classes=('MenuItem', 'MenuButton', 'MenuPanel'), rows=True):
    """A ``MenuWidget`` with *n* items of *classes* (class tags at +0, listed in *vt*); item 0
    (id 0) carries a row table (+0xb0: 8 row pointers, +0xe0 the active one) as the target
    window's list does.  Returns the widget's address."""
    def new_item(cls, ident, depth=0):
        it = pool.alloc(0x140)
        mem.w64(it, W.CLASS_TAGS[cls])
        vt.append(it)
        mem.w32(it + W.I_ID, ident)
        mem.w8(it + W.I_VISIBLE, r.choice((1, 1, 1, 0)))
        mem.w8(it + W.I_ENABLED, r.choice((1, 1, 0)))
        mem.w8(it + W.B_PRESSED, r.choice((0, 1)))
        for off, v in ((W.I_X, r.choice((0.0, 12.0, 100.5, 300.0))), (W.I_Y, r.choice((0.0, 8.0, 40.25, 200.0))),
                       (W.I_W, r.choice((0.0, 64.0, 120.0, 494.0, 33.5))), (W.I_H, r.choice((0.0, 24.0, 50.0, 17.5))),
                       (W.B_TX, r.choice((0.0, 0.0, 4.0, -8.5))), (W.B_TY, r.choice((0.0, 0.0, 2.0, 30.0)))):
            mem.wf32(it + off, v)
        lab = r.choice(LABELS) if r.random() < 0.8 else _word(r)
        mem.w64(it + W.B_LABEL, pool.cstr(lab))
        if cls == 'MenuPanel':
            head = 0
            for k in range(r.choice((0, 1, 2, 3)) if depth == 0 else 0):
                node = pool.alloc(0x18)
                mem.w64(node + 0x10, new_item(r.choice(('MenuItem', 'MenuButton')), 100 + k, depth + 1))
                mem.w64(node, head)
                head = node
            mem.w64(it + W.P_ITEMS, head)
        return it
    w = pool.alloc(0x40)
    n = n if n is not None else r.choice((0, 1, 2, 3, 4))
    its = [new_item(r.choice(classes), k) for k in range(n)]
    if rows and its:
        tab = pool.alloc(0x40)
        row_objs = []
        for k in range(8):
            if r.random() < 0.8:
                ro = pool.alloc(0xc0)
                mem.w8(ro + W.I_ENABLED, r.choice((1, 1, 0)))
                mem.w8(ro + 0xb8, r.getrandbits(8))
                mem.w8(ro + 0xb9, r.getrandbits(8))
                mem.w64(tab + 8 * k, ro)
                row_objs.append(ro)
        mem.w64(its[0] + 0xb0, tab)
        mem.w64(its[0] + 0xe0, r.choice(row_objs + [0]) if row_objs else 0)
    head = 0
    for it in reversed(its):
        node = pool.alloc(0x18)
        mem.w64(node + 0x10, it)
        mem.w64(node, head)
        head = node
    mem.w64(w + W.W_ITEMS, head)
    return w


DESCS = [b'Restores HP.', b'A sword.\nSharp.', b'<cha0> feels better', b'', 'HPを回復'.encode(),
         b'Deals damage to one enemy. Long text that wraps over the window edge.']


def add_item_world(r, mem, pool, screen, vt):
    """The bag, item counts and fields, the GameClass list, the field commands, the spells'
    fields and fusions, the Recollect pool, the MenuClass words the three screens read, a party
    member in the selected slot, the target window."""
    gc = M.GC_BASE
    mc = gc + S.MENU
    m = mem
    descs = [pool.cstr(d) for d in DESCS] + [pool.cstr(_word(r) + b' <' + _tag(r).encode() + b'> ' + _word(r))
                                             for _ in range(4)]
    for i in range(T.ITEM_COUNT):
        a = gc + T.GC_ITEMS + i * T.ITEM_SIZE
        m.w64(a + 8, r.choice(descs))
        m.w16(a + 0x20, r.choice((0, 0, 1, 2, 3, 8, 9, r.getrandbits(5))))
        m.w8(a + 0x18, r.choice((0, 0xd, 0xe, 1, r.randrange(20))))
        m.w16(a + 0x38, r.choice((0, 1, 5, 100, 255, -3)))
        m.w32(a + 0x5c, r.choice((0, 0, 1, 0xfffff, r.getrandbits(20))))
        m.w8(a + 0x10, r.choice((0, 0xf, 0x18, 0x19, r.randrange(26))))
    bag = pool.alloc(4 * 0x200)
    for k in range(0x200):
        m.w32(bag + 4 * k, r.choice((0, 0, 1, r.randrange(T.ITEM_COUNT), r.randrange(T.ITEM_COUNT))))
    m.w64(gc + SI.GC_BAG, bag)
    counts = pool.alloc(4 * T.ITEM_COUNT)
    for k in range(T.ITEM_COUNT):
        m.w32(counts + 4 * k, r.choice((0, 1, 9, 99, 255, r.randint(-5, 999))))
    m.w64(gc + SI.GC_COUNTS, counts)
    # the GameClass list: spells (Magic) or items (Equip)
    n = r.choice((0, 1, 5, 12, 30))
    m.w32(gc + SI.GC_LIST_N, n)
    m.w32(gc + SI.GC_LIST_KIND, r.choice((2, 3, 4, 0)))
    m.w32(gc + SI.GC_LIST_CUR, r.randrange(max(1, n)))
    m.w32(gc + SI.GC_LIST_CUR2, r.randrange(max(1, n)))
    for k in range(n + 2):
        e = r.choice((0, r.randrange(1, 32))) if screen == 'magic' else r.choice((0, r.randrange(1, T.ITEM_COUNT)))
        m.w32(gc + SI.GC_LIST + 4 * k, e)
        m.w16(gc + SI.GC_LIST_ICON + 2 * k, r.choice((0, 0x8a, r.randrange(1, 0x90))))
    for k in range(0x280 // 32):
        m.w32(gc + S.GC_LISTSEL + 4 * k, r.getrandbits(32))
    # field commands
    nc = r.choice((0, 1, 4, 9))
    cmds = pool.alloc(4 * 16)
    for k in range(16):
        m.w32(cmds + 4 * k, r.randrange(32))
    ok = pool.alloc(32)
    for k in range(32):
        m.w8(ok + k, r.choice((0, 1)))
    m.w64(gc + SI.GC_CMDS, cmds)
    m.w64(gc + SI.GC_CMDS_OK, ok)
    m.w32(gc + SI.GC_CMDS_N, nc)
    cmd = m.u64(gc + T.GC_CMD_ABIL)
    for k in range(32):
        m.w64(cmd + 0x30 * k + 8, r.choice(descs))
    mag = m.u64(gc + T.GC_MAGIC)
    for k in range(32):
        a = mag + 0x58 * k
        m.w64(a + 8, r.choice(descs))
        m.w8(a + 0x10, r.choice((0, 1, 2, 3, 4, 0x10, 0x10)))
        m.w8(a + 0x11, r.randrange(16))
        m.w8(a + 0x18, r.choice((0, 1, 2, 3)))
        m.w8(a + 0x19, r.getrandbits(8))
    nf = r.choice((0, 2, 6))
    fus = pool.alloc(12 * 6)
    for k in range(nf):
        vals = (r.randrange(32), 0, r.choice((0, 1, 2, 3)), r.randrange(32), r.choice((0, 1, 2)), r.randrange(32))
        for j, v in enumerate(vals):
            m.w16(fus + 12 * k + 2 * j, v)
    m.w32(gc + S.GC_FUSION_N, nf)
    m.w64(gc + S.GC_FUSION, fus)
    for k in range(5):
        m.w32(gc + S.GC_MEMORY + 4 * k, r.choice((0, 1, 50, 254, 255, 300)))
    for k in range(3):
        m.w8(gc + S.GC_JOBS_LEARNT + k, r.getrandbits(8))
    m.w8(gc + SI.GC_BATTLE_FLAG, r.choice((0, 1)))
    m.w8(gc + SI.GC_MENU_FLAGS, r.getrandbits(3))
    m.w32(gc + S.GC_MODE, r.choice((3, 3, 0, 1)))
    # MenuClass words
    for off, v in ((SI.MN_CUR, r.randrange(16) if screen != 'magic' else r.randrange(max(1, min(nc, 16)))),
                   (SI.MN_CUR2, r.randrange(5)), (SI.MN_CUR3, r.randrange(max(1, n))), (SI.MN_ITEM_REC, r.randrange(3)),
                   (SI.MN_SORT_SHOWN, r.randrange(3)), (SI.MN_EQUIP_SORT, r.randrange(3)),
                   (SI.MN_MAGIC_ALL, r.choice((0, 1, 2))), (SI.MN_MEM_USED, r.choice((0, 1, 3)))):
        m.w32(mc + off, v)
    m.w8(mc + SI.MN_SELECT_ALL, r.choice((0, 1, 2, 3)))
    for k in range(5):
        m.w32(mc + SI.MN_MEM_DELTA + 4 * k, r.choice((0, 0, 1, 5, 100, -2)))
    for k in range(13):                                 # +0x308 / +0x33c: 13 ints each (then +0x370)
        m.w32(mc + SI.MN_STAT_OLD + 4 * k, r.choice((0, 10, 99, r.randrange(200))))
        m.w32(mc + SI.MN_STAT_NEW + 4 * k, r.choice((0, 10, 99, r.randrange(200))))
    m.w32(mc + S.L_SCROLL, r.choice((0, 0, 10, 44, 100)))
    m.w32(mc + S.L_ROW_H, r.choice((0, 24, 44, 50)))
    side = m.s32(gc + T.GC_PARTY_SIDE)
    sel = m.s32(mc + S.MN_SEL_MEMBER)
    m.w32(gc + T.GC_PARTY + side * 0x20 + 4 * sel, r.randrange(8))
    k = r.random()
    m.w64(mc + 0xc18, build_widget(r, mem, pool, vt) if k < 0.3 else target_window(r, mem, pool, vt) if k < 0.8 else 0)


def target_window(r, mem, pool, vt):
    """The target window as ``MenuClass::InitMenuItemCtrl(1)`` builds it: item 0 a
    ``JobsMenuItemListControl`` of eight member rows (``JobsMenuMemberInfoItem``, panel mode 2),
    the *all* button (``JobsMenuButton``)."""
    gc = M.GC_BASE
    lc = new_widget_item(r, mem, pool, vt, 'JobsMenuItemListControl', 0, gc, depth=1)
    tab = pool.alloc(0x40)
    rows = []
    for k in range(8):
        if r.random() < 0.85:
            it = new_widget_item(r, mem, pool, vt, 'JobsMenuMemberInfoItem', 0, gc, depth=1)
            mem.w32(it + 0xa4, 2)
            mem.w8(it + 0xba, 1)
            mem.wf32(it + W.I_Y, 50.0 * k)
            mem.wf32(it + W.I_W, 494.0)
            mem.wf32(it + W.I_H, 50.0)
            mem.w64(tab + 8 * k, it)
            rows.append(it)
    mem.w32(lc + 0xac, 8)
    mem.w64(lc + 0xb0, tab)
    mem.w64(lc + 0xe0, r.choice(rows + [0]) if rows else 0)
    head = 0
    for it in reversed([lc] + ([new_widget_item(r, mem, pool, vt, 'JobsMenuButton', 1, gc, depth=1)]
                               if r.random() < 0.5 else [])):
        node = pool.alloc(0x18)
        mem.w64(node + 0x10, it)
        mem.w64(node, head)
        head = node
    w = pool.alloc(0x40)
    mem.w64(w + W.W_ITEMS, head)
    return w


ITEM_SCREENS = ('item', 'magic', 'equip', 'pieces')


def sane_records(r, mem, n=0x230):
    """The records a screen draws, kept drawable: no item icons (the screens fill int slot 0 with
    counts and stats), widths a word fits in."""
    lay = mem.u64(M.GC_BASE + D.GC_LAYOUT)
    for i in range(n):
        a = lay + 2 + 14 * i
        if mem.u8(a) == 11:
            mem.w8(a, 8)
        if mem.u8(a + 1) & 0x80:                        # a widget's label is system string (param)
            mem.write(a + 1, bytes(2))
        w = mem.u8(a + 9) << 8 | mem.u8(a + 10)
        if w < 0xa0:
            mem.write(a + 9, r.choice((0xa0, 0x140, 0x23c, 0x280)).to_bytes(2, 'big'))


def gen_items(r):
    st = TO._text_state(r)
    st.pop('gc', None)
    st['gfx'] = TO._field_gfx(r)
    mem, pool = build_world(r)
    add_layout_world(r, mem, pool, n_rec=0x230, screen=True)
    add_menu_world(r, mem, pool)
    screen = r.choice(ITEM_SCREENS)
    vt = []
    add_item_world(r, mem, pool, screen, vt)
    sane_records(r, mem)
    st['world'] = M.encode(mem)
    st['vtables'] = vt
    st['syn'] = {'ref': r.getrandbits(16), 'bsc': r.getrandbits(16), 'save': r.getrandbits(1), 'tele': r.getrandbits(1)}
    st['globals'] = {'g_ActivePartyCount': [4, r.choice((0, 1, 3, 5, 8))], 'g_IsE3Mode': [1, r.choice((0, 0, 1))],
                     's_ListRowCountAdj': [4, r.choice((0, 0, 1, 2, -1, -5, -6, -7))]}
    gc = M.GC_BASE
    mc = gc + S.MENU
    body = []
    for _ in range(r.choice((1, 2, 3))):
        if screen == 'pieces':
            k = r.random()
            item = gc + T.GC_ITEMS + T.ITEM_SIZE * r.randrange(T.ITEM_COUNT)
            if k < 0.3:
                body.append(['menuitem', r.choice((item, item, 0)), r.randint(-5, 999), r.randint(0, 600), r.randint(0, 380),
                             r.choice((0x11, 0x12, 9, 0x39, 0))])
            elif k < 0.45:
                body.append(['itemdata', item, r.randint(0, 600), r.randint(0, 380)])
            elif k < 0.65:
                body.append(['detail', item])
            elif k < 0.85:
                body.append(['mhelp', r.randrange(32), r.randint(0, 300), r.randint(0, 300)])
            else:
                body.append(['usesel', r.choice((0, 1, 2, 3))])
        else:
            states = {'item': tuple(range(14)) + (6, 6, 5, 10, -1), 'magic': (0, 0, 1, 1, 2, 3, -1),
                      'equip': (0, 1, 1, 2, 2, 10, 11, 3, 12)}[screen]
            body += [['w32', mc + S.MN_STATE, r.choice(states)], [screen]]
    ops = list(body)
    for _ in range(r.choice((1, 1, 2))):
        ops.append(['sync', 1])
        ops += [list(op) for op in body]
    return {'case': 'items', 'state': st, 'args': {'ops': ops}}


def _edge_items(r, save, tele):
    """Every item-row rule (flags +0x20 bits 0 / 1 / 3, the types 0 / 0xF / 0x18, the use kinds
    0 / 0xD / 0xE, mode 3 or not, the battle byte, MenuClass +0x1d bit 2), every spell's help
    with fusions of each part kind, the target window both ways, the Equip candidates with
    their changes, the Item target and Memory states with an item under the cursor."""
    case = gen_items(r)
    case['state']['syn'].update(save=save, tele=tele)
    mem = M.decode(case['state']['world'])
    gc = M.GC_BASE
    mc = gc + S.MENU
    ops = []
    k = 1
    for f in (0, 1, 2, 3, 8, 9):
        for typ, use in ((0, 0), (0xf, 0), (5, 0), (0x18, 0), (5, 0xd), (5, 0xe), (5, 5), (5, 0)):
            a = gc + T.GC_ITEMS + k * T.ITEM_SIZE
            mem.w16(a + 0x20, f)
            mem.w8(a + 0x10, typ)
            mem.w8(a + 0x18, use)
            k += 1
    for mode in (3, 0):
        for battle in (0, 1):
            for b1d in (0, 4):
                ops += [['w32', gc + S.GC_MODE, mode], ['w8', gc + SI.GC_BATTLE_FLAG, battle], ['w8', mc + 0x1d, b1d]]
                ops += [['menuitem', gc + T.GC_ITEMS + i * T.ITEM_SIZE, i, 20, 40 + i, 0x11] for i in range(1, k)]
    mag = mem.u64(gc + T.GC_MAGIC)
    fus = mem.u64(gc + S.GC_FUSION)
    for j, (sp, k1, k2) in enumerate(((3, 0, 1), (4, 1, 2), (5, 2, 0), (6, 2, 2))):
        for i, v in enumerate((sp, 0, k1, 7, k2, 9)):
            mem.w16(fus + 12 * j + 2 * i, v)
        mem.w8(mag + 0x58 * sp + 0x10, 0x10)
    mem.w64(gc + S.GC_FUSION, fus)
    mem.w32(gc + S.GC_FUSION_N, 4)
    ops += [['mhelp', sp, 10, 20] for sp in range(32)]
    ops += [['usesel', v] for v in (0, 1, 2, 3)]
    for i in range(0x280 // 32):
        mem.w32(gc + S.GC_LISTSEL + 4 * i, 0xffffffff)
    for i in range(0x200):
        mem.w32(mem.u64(gc + SI.GC_BAG) + 4 * i, 1 + i % 40)
    for st_ in (2, 11, 1, 10):
        ops += [['w32', mc + S.MN_STATE, st_], ['equip']]
    for st_ in (5, 10, 6, 4, 2, 12):
        ops += [['w32', mc + S.MN_STATE, st_], ['item']]
    case['state']['world'] = M.encode(mem)
    case['args']['ops'] = ops
    return case


def edge_items_a(r):
    return _edge_items(r, 0, 1)


def edge_items_b(r):
    return _edge_items(r, 1, 0)


def items_op(o, op, g, gc, max_ins):
    done, v = _common_op(o, op, g, gc, max_ins)
    if done:
        return v
    k, a = op[0], op[1:]
    mc = gc + S.MENU
    sym = o.syms[ISYM[k]]

    def call(*args):
        return o.call(sym, *args, max_ins=max_ins)
    if k in ('item', 'magic', 'equip'):
        call(mc, g)
    elif k in ('menuitem', 'itemdata', 'detail'):
        call(mc, *a)
    elif k == 'mhelp':
        call(mc, g, *a)
    elif k == 'usesel':
        call(mc, g, 0, 0, 0, a[0])
    else:
        raise ValueError(k)
    return None


def arm_items(o, case):
    return _run_ops(o, case, lambda op, g, gc, max_ins: items_op(o, op, g, gc, max_ins))




# ------------------------------------------------------------------ the touch widgets ---
WIDGET_CLASSES = tuple(c for c in W.CLASSES if c != 'JobsMenuSlidePad')
WLABELS = LABELS + [b'Two\nlines', b'A long button label here', 'ジョブ'.encode()]


def new_widget_item(r, mem, pool, vt, cls, ident, gc, depth=0):
    """A widget item of class *cls* with its class's fields set (children for the lists)."""
    m = mem
    it = pool.alloc(0x180)
    m.w64(it, W.CLASS_TAGS[cls])
    vt.append(it)
    m.w32(it + W.I_ID, ident)
    for off in (0xd, 0xe, 0xf, 0x12, 0x14):
        m.w8(it + off, r.choice((0, 1, 1)))
    m.w8(it + W.I_VISIBLE, r.choice((1, 1, 1, 0)))
    m.w32(it + 0x18, r.choice((0, 1, 2)))
    parent = pool.alloc(0x20)
    m.w64(parent + 8, r.choice((it, 0)))
    m.w64(it + 0x20, parent)
    for off, choices in ((W.I_X, (0.0, 12.0, 100.5, 300.0)), (W.I_Y, (0.0, 8.0, 40.25, 200.0)),
                         (W.I_W, (0.0, 64.0, 120.0, 494.0, 33.5, 300.0)), (W.I_H, (24.0, 50.0, 17.5, 200.0, 0.0)),
                         (0x48, (0.0, 100.0, 600.0)), (0x4c, (0.0, 50.0, 400.0)),
                         (0x50, (0.0, 0.0, -10.5, 4.0)), (0x54, (0.0, 0.0, -30.0, 12.0, -0.0)),
                         (0x84, (0.0, 4.0, 10.5))):
        m.wf32(it + off, r.choice(choices))
    m.w32(it + 0x70, r.choice((0, 0, 12, 14, 20)))
    m.w32(it + 0x74, r.choice((-1, 0x808080ff, 0xff0000ff, 0x40)))
    m.w64(it + W.B_LABEL, r.choice((0, pool.cstr(r.choice(WLABELS)), pool.cstr(_word(r)))))
    if cls == 'MenuButton' and not m.u64(it + W.B_LABEL):
        m.w64(it + W.B_LABEL, pool.cstr(r.choice(WLABELS)))
    m.w32(it + 0x80, r.choice((0, 2, 4, 6)))
    for off in (0xb4, 0xb5, 0xb6, 0xb7, 0xb8, 0xb9, 0xba, 0xbb):
        m.w8(it + off, r.choice((0, 1)))
    mc = gc + S.MENU
    member = gc + T.GC_MEMBERS + T.MEMBER_SIZE * r.randrange(8)
    ctrl = mem.u64(mc + S.MN_ANIMS + 8 * r.randrange(24))
    if cls == 'JobsMenuButton':
        m.w32(it + 0xa4, r.choice(tuple(range(13))))
        m.w32(it + 0xa8, r.choice((-1, -1, 0x12, 0x40, 3)))
        m.w32(it + 0xb0, r.choice((0xff, 0xa0, 0x80)))
        m.w32(it + 0xbc, r.choice((0, 0, 1, 2, 3)))
    elif cls in ('JobsMenuItemListControl',):
        m.w32(it + 0xa4, r.choice((0, 1, 2, 3)))
        m.w8(it + 0xa8, r.choice((0, 1)))
        n = r.choice((0, 1, 3, 8)) if depth == 0 else 0
        tab = pool.alloc(8 * max(1, n))
        for k in range(n):
            ch = r.choice(('JobsMenuMemberInfoItem', 'JobsMenuMemberInfoItem', 'JobsMenuButton', 'MenuItem', 0))
            if ch:
                child = new_widget_item(r, mem, pool, vt, ch, 50 + k, gc, depth + 1)
                m.wf32(child + W.I_Y, 50.0 * k)
                m.w64(tab + 8 * k, child)
        m.w32(it + 0xac, n)
        m.w64(it + 0xb0, tab)
    elif cls == 'JobsMenuMemberInfoItem':
        m.w32(it + 0xa4, r.choice((0, 1, 2, 3)))
        m.w64(it + 0xa8, r.choice((member, member, 0)))
        m.w64(it + 0xb0, ctrl)
    elif cls in ('JobsMenuScrollBar', 'JobsMenuHolizontalBar'):
        m.w32(it + 0xa4, r.choice((0, 1, 10, 100)))
        m.w32(it + 0xa8, r.choice((0, 3, 50, 100)))
        m.w32(it + 0xac, r.choice((0, 8, 20, 40)))
    elif cls == 'JobsMenuMoveButton':
        m.w32(it + 0xa8, r.choice((0x12, 0x40, 2)))
        m.w32(it + 0xac, r.getrandbits(32))
    elif cls == 'JobsMenuListControl':
        rows, cols = r.choice((0, 1, 3, 6)), r.choice((0, 1, 2, 3))
        m.w32(it + 0xa4, rows)
        m.w32(it + 0xa8, cols)
        m.w32(it + 0xac, r.choice((0, 1, 2)))
        m.w8(it + 0xb0, r.choice((0, 1)))
        m.w8(it + 0xb1, r.choice((0, 1)))
        m.w32(it + 0xb4, r.choice((0, 0, 12, 14)))
        m.w8(it + 0xb8, r.choice((0, 0, 1)))
        n = r.choice((0, 2, 5, 12, 20))
        m.w32(it + 0xc0, n)
        ents = pool.alloc(0x18 * max(1, n))
        for k in range(n):
            e = ents + 0x18 * k
            m.w8(e, r.choice((0, 1, 1)))
            m.w32(e + 4, r.choice((-1, -1, 0x12, 0x3a, 0x86)))
            m.w64(e + 8, r.choice((0, pool.cstr(_word(r)), pool.cstr(r.choice(WLABELS)))))
            m.w32(e + 0x14, r.choice((0, 0, 1, 99)))
        m.w64(it + 0xc8, ents)
        for off, choices in ((0xd0, (0.0, 64.0, 98.5, 160.0)), (0xd4, (24.0, 40.0, 0.0, 32.5)),
                             (0xd8, (0.0, 8.0, 30.0)), (0xdc, (0.0, 12.0, 20.0))):
            m.wf32(it + off, r.choice(choices))
        m.w32(it + 0xe0, r.choice((0x11, 0x12, 9, 0x31)))
        for off in (0xe4, 0xe5, 0xe6, 0xf4, 0xf5):
            m.w8(it + off, r.choice((0, 1)))
        m.w32(it + 0xf8, r.choice((-1, 0, 1, 3, 7)))
        m.w32(it + 0x100, r.choice((-1, 0, 2)))
        m.w32(it + 0x10c, r.getrandbits(32))
        m.w32(it + 0x110, r.getrandbits(8))
    elif cls == 'JobsMenuEquipList':
        rec = pool.alloc(0x170)
        m.w64(rec + 8, member)
        m.w32(rec + 0x164, r.choice((0, 0, 1, r.randrange(1, T.ITEM_COUNT))))
        m.w32(rec + 0x168, r.choice((0, 0, 1, r.randrange(1, T.ITEM_COUNT))))
        m.w64(it + 0xa8, rec)
        m.w32(it + 0xb0, r.choice((0, 1, 2)))
    elif cls == 'PurchaseItemCell':
        prod = pool.alloc(0x40)
        m.w64(prod, pool.cstr(r.choice(WLABELS + [b'A product with a rather long name that wraps'])))
        m.w64(prod + 0x10, r.choice((0, pool.cstr(b'$0.99'), pool.cstr('¥120'.encode()))))
        m.w8(prod + 0x29, r.choice((0, 1)))
        m.w64(it + 0xa8, r.choice((prod, prod, 0)))
        m.w32(it + 0xb0, r.randrange(8))
    elif cls == 'MenuPanel':
        head = 0
        for k in range(r.choice((0, 1, 2)) if depth == 0 else 0):
            node = pool.alloc(0x18)
            m.w64(node + 0x10, new_widget_item(r, mem, pool, vt, r.choice(WIDGET_CLASSES[:2] + ('JobsMenuButton',)),
                                               100 + k, gc, depth + 1))
            m.w64(node, head)
            head = node
        m.w64(it + W.P_ITEMS, head)
    return it


def _widget_base(r):
    """The world a widget draws in: members, controllers, layout records, item types, the
    system save bytes (+0x17570), the menu's member-panel mode (+0x34a50)."""
    st = TO._text_state(r)
    st.pop('gc', None)
    st['gfx'] = TO._field_gfx(r)
    mem, pool = build_world(r)
    add_layout_world(r, mem, pool, n_rec=0x230, screen=True)
    add_menu_world(r, mem, pool)
    sane_records(r, mem)
    gc = M.GC_BASE
    save = pool.alloc(0x40)
    for k in range(0x40):
        mem.w8(save + k, r.choice((0, 0, 1)))
    mem.w64(gc + 0x17570, save)
    mem.w32(gc + 0x34a50, r.choice((0, 1, 2)))
    for i in range(T.ITEM_COUNT):
        mem.w8(gc + T.GC_ITEMS + i * T.ITEM_SIZE + 0x10, r.randrange(26))
    st['syn'] = {'ref': r.getrandbits(16), 'bsc': r.getrandbits(16), 'icon': r.getrandbits(16)}
    st['globals'] = {'g_ActivePartyCount': [4, r.choice((1, 3, 5))]}
    return st, mem, pool, gc


def gen_widget(r):
    st, mem, pool, gc = _widget_base(r)
    vt = []
    body = []
    for _ in range(r.choice((1, 2, 3))):
        if r.random() < 0.5:
            w = pool.alloc(0x40)
            head = 0
            for k in range(r.choice((1, 2, 3))):
                node = pool.alloc(0x18)
                mem.w64(node + 0x10, new_widget_item(r, mem, pool, vt, r.choice(WIDGET_CLASSES), k, gc))
                mem.w64(node, head)
                head = node
            mem.w64(w + W.W_ITEMS, head)
            body.append(['wdraw', w])
        else:
            body.append(['witem', new_widget_item(r, mem, pool, vt, r.choice(WIDGET_CLASSES), 0, gc)])
        if r.random() < 0.3:
            body.append(['frame', r.getrandbits(32)])
    st['world'] = M.encode(mem)
    st['vtables'] = vt
    ops = list(body)
    for _ in range(r.choice((1, 1, 2))):
        ops.append(['sync', 1])
        ops += [list(op) for op in body]
    return {'case': 'widget', 'state': st, 'args': {'ops': ops}}


def edge_widget(r):
    """Each widget class through its branches: every ``JobsMenuButton`` face with and without
    its state bytes, icon, label mode, alignment and font size; list grids with a header, the
    selection in both states and each frame flag, labels with icons and numbers, the move hand
    and both arrows; member rows in each panel mode."""
    st, mem, pool, gc = _widget_base(r)
    vt = []
    ops = []
    for kind in range(13):
        for k in range(4):
            b = new_widget_item(r, mem, pool, vt, 'JobsMenuButton', kind, gc)
            m = mem
            m.w32(b + 0xa4, kind)
            for off, v in ((0xf, k & 1), (0x12, k >> 1), (0xb7, 1 if k else 0), (0xb8, k & 1), (0xb5, 1), (0xb6, k == 3),
                           (0xb4, k == 2), (0xe, k & 1), (0xd, 1), (0xb6, k >= 2)):
                m.w8(b + off, int(v))
            m.w32(b + 0xa8, (-1, 0x12, 0x40, -5)[k])
            m.w32(b + 0xbc, k % 3)
            m.w32(b + 0x80, (0, 2, 4, 6)[k])
            m.w32(b + 0x70, (0, 12, 0, 20)[k])
            m.w64(b + W.B_LABEL, pool.cstr((b'OK', b'Two\nlines', b'Job', b'')[k]) if k != 3 else 0)
            m.wf32(b + W.I_W, 120.0)
            m.wf32(b + W.I_H, 40.0)
            ops += [['frame', (0, 37, 40, 0x7fffffff)[k]], ['witem', b]]
    for header in (0, 1):
        for st_, fl in ((0, 0), (2, 1), (0, 2), (1, 3)):
            lc = new_widget_item(r, mem, pool, vt, 'JobsMenuListControl', 0, gc)
            m = mem
            for off, v in ((0xa4, 3), (0xa8, 2), (0xac, fl % 3), (0xc0, 5), (0xf8, (0, 1, 3, 4)[fl]),
                           (0x100, (1, 2, 0, 4)[fl]), (0x18, st_), (0xe0, 0x11), (0x10c, 8 * fl), (0x110, fl),
                           (0xb4, (0, 12, 14, 0)[fl])):
                m.w32(lc + off, v)
            for off, v in ((0xb0, 1), (0xb1, 1), (0xb8, header), (0xe4, fl & 1), (0xe5, fl == 3), (0xe6, fl == 2),
                           (0xf4, fl & 1), (0xf5, fl >> 1 & 1)):
                m.w8(lc + off, int(v))
            for off, v in ((W.I_X, 10.0), (W.I_Y, 20.0), (W.I_W, 300.0), (W.I_H, 130.0), (0xd0, 140.0), (0xd4, 40.0),
                           (0xd8, 8.0), (0xdc, 20.0), (0x50, (0.0, -4.0, 0.0, 2.5)[fl]), (0x54, (0.0, -20.0, 12.0, -0.0)[fl])):
                m.wf32(lc + off, v)
            ents = pool.alloc(0x18 * 5)
            for k in range(5):
                e = ents + 0x18 * k
                m.w8(e, k & 1)
                m.w32(e + 4, (-1, 0x12, 0x3a, -1, 0x86)[k])
                m.w64(e + 8, pool.cstr((b'Knight', b'Fire', b'', b'Two\nlines', 'ジョブ'.encode())[k]) if k != 3 or fl else 0)
                m.w32(e + 0x14, (0, 3, 99, 0, 1)[k])
            m.w64(lc + 0xc8, ents)
            ops.append(['witem', lc])
    for mode in (0, 1, 2, 3):
        for k in range(2):
            it = new_widget_item(r, mem, pool, vt, 'JobsMenuMemberInfoItem', 0, gc)
            mem.w32(it + 0xa4, mode)
            mem.w64(it + 0xa8, gc + T.GC_MEMBERS + T.MEMBER_SIZE * (mode + 2 * k))
            mem.w64(it + 0xb0, mem.u64(gc + S.MENU + S.MN_ANIMS + 8 * k))
            for off in (0xb8, 0xb9, 0xba, 0xbb, 0xe, 0xf):
                mem.w8(it + off, k)
            ops += [['frame', 3 * mode + k], ['witem', it]]
    st['world'] = M.encode(mem)
    st['vtables'] = vt
    return {'case': 'widget', 'state': st, 'args': {'ops': ops + [['sync', 1]] + [list(op) for op in ops]}}


def widget_op(o, op, g, gc, max_ins):
    done, v = _common_op(o, op, g, gc, max_ins)
    if done:
        return v
    k, a = op[0], op[1:]
    if k == 'wdraw':
        o.call(o.syms['_ZN10MenuWidget4DrawER13MtxGraphics3D'], a[0], g, max_ins=max_ins)
    elif k == 'witem':
        cls = o.vt_class[a[0]]
        o.call(o.syms[WDRAW[cls]], a[0], g, max_ins=max_ins)
    else:
        raise ValueError(k)
    return None


def arm_widget(o, case):
    mem = M.decode(case['state']['world'])
    o.vt_class = {a: W.TAG_CLASS[mem.u64(a)] for a in case['state'].get('vtables', ())}
    return _run_ops(o, case, lambda op, g, gc, max_ins: widget_op(o, op, g, gc, max_ins))




# ------------------------------------------------------------------ the Ability / Job screens ---
def add_job_world(r, mem, pool):
    """The learnt abilities (+0x2152c), the job grid (+0x370 jobs, +0x3c0 count, +0x788 their
    controllers, +0x7f8), the jobs' ability lists (+0x54 kinds, +0x68 ids, +0x2c points),
    the passive abilities' help fields, the member in the selected slot."""
    gc = M.GC_BASE
    mc = gc + S.MENU
    m = mem
    for k in range(64):
        m.w32(gc + SJ.GC_LEARNT + 4 * k, r.randrange(1, 32))
    jobs = m.u64(gc + T.GC_JOBS)
    for j in range(24):
        a = jobs + 0x98 * j
        m.w64(a + 8, pool.cstr(r.choice(DESCS)))
        for e in range(20):
            m.w8(a + 0x54 + e, r.choice((0, 1, 2, 3, 3)))
            m.w16(a + 0x68 + 2 * e, r.choice((1, r.randrange(32))))
    pas = m.u64(gc + T.GC_PAS_ABIL)
    for k in range(32):
        m.w64(pas + 0x30 * k + 8, pool.cstr(r.choice(DESCS)))
        m.w8(pas + 0x30 * k + 0x10, r.getrandbits(8))
    n = r.choice((0, 3, 4, 8, 13, 14))
    m.w32(mc + SJ.MN_JOB_N, n)
    for k in range(16):
        m.w32(mc + SJ.MN_JOBS + 4 * k, r.randrange(24))
        c = pool.alloc(0x100)
        m.w64(c + 0x28, pool.alloc(0x40))
        m.w64(mc + SJ.MN_JOB_ANIMS + 8 * k, c)
    c = pool.alloc(0x100)
    m.w64(mc + 0x7f8, c)
    m.w32(mc + SJ.MN_JOB_ABIL_N, r.choice((0, 5, 20)))
    m.w32(mc + SJ.MN_JOB_CUR, r.randrange(2))
    m.w32(mc + SJ.MN_ABIL_HELP, r.randrange(4))
    for off, v in ((SI.MN_CUR, r.choice((0, 1, 2, 5, r.randrange(max(1, n) if n else 1)))), (SI.MN_CUR2, r.randrange(5))):
        m.w32(mc + off, v)
    m.w32(mc + S.L_ROWS, r.choice((0, 3, 10, 30)))
    for k in range(13):                                 # +0x308 / +0x33c: 13 ints each (then +0x370)
        m.w32(mc + SI.MN_STAT_OLD + 4 * k, r.choice((0, 10, 99, r.randrange(200))))
        m.w32(mc + SI.MN_STAT_NEW + 4 * k, r.choice((0, 10, 99, r.randrange(200))))
    m.w32(mc + S.L_SCROLL, r.choice((0, 0, 10, 44, 100)))
    m.w8(gc + SI.GC_MENU_FLAGS, r.getrandbits(3))
    side = m.s32(gc + T.GC_PARTY_SIDE)
    sel = m.s32(mc + S.MN_SEL_MEMBER)
    m.w32(gc + T.GC_PARTY + side * 0x20 + 4 * sel, r.randrange(8))
    for k in range(0x280 // 32):
        m.w32(gc + S.GC_LISTSEL + 4 * k, r.getrandbits(32))


def gen_jobs(r):
    st = TO._text_state(r)
    st.pop('gc', None)
    st['gfx'] = TO._field_gfx(r)
    mem, pool = build_world(r)
    add_layout_world(r, mem, pool, n_rec=0x230, screen=True)
    add_menu_world(r, mem, pool)
    add_job_world(r, mem, pool)
    sane_records(r, mem)
    st['world'] = M.encode(mem)
    st['syn'] = {'ref': r.getrandbits(16), 'bsc': r.getrandbits(16)}
    st['globals'] = {'g_ActivePartyCount': [4, r.choice((0, 1, 3, 5, 8))],
                     's_ListRowCountAdj': [4, r.choice((0, 0, 1, 2, -1, -5, -6))]}
    mc = M.GC_BASE + S.MENU
    screen = r.choice(('ability', 'job'))
    states = {'ability': (0, 0, 1, 2, 3, 0x14, 0x15, 0x16, 20, -1), 'job': (0, 0, 1, 1, 2, 2, 2, 10, 3)}[screen]
    body = []
    for _ in range(r.choice((1, 2, 3))):
        body += [['w32', mc + S.MN_STATE, r.choice(states)], ['w32', mc + SI.MN_CUR2, r.choice((0, 1, 2))], [screen]]
    ops = list(body)
    for _ in range(r.choice((1, 1, 2))):
        ops.append(['sync', 1])
        ops += [list(op) for op in body]
    return {'case': 'jobs', 'state': st, 'args': {'ops': ops}}


def edge_jobs(r):
    """Masters and not, at job level 19 / 20, jobs with and without levels: both screens in
    every state they draw differently, the job grid full (13 + 1), the ability list scrolled."""
    case = gen_jobs(r)
    mem = M.decode(case['state']['world'])
    gc = M.GC_BASE
    mc = gc + S.MENU
    jobs = mem.u64(gc + T.GC_JOBS)
    side = mem.s32(gc + T.GC_PARTY_SIDE)
    sel = mem.s32(mc + S.MN_SEL_MEMBER)
    mem.w32(mc + SJ.MN_JOB_N, 14)
    for j in range(24):
        mem.w8(jobs + 0x98 * j + 0x91, j & 1)
    ops = []
    for mid, (bc, lv) in enumerate(((1, 20), (1, 19), (0, 20), (1, 25))):
        b = gc + T.GC_MEMBERS + mid * T.MEMBER_SIZE
        mem.w8(b + 0xbc, bc)
        for j in range(24):
            mem.w8(b + 0xc4 + j, (lv, lv - 5, 0x14, 3)[j % 4])
            mem.w8(b + 0xd8 + j, (20, 25, 3, 19)[j % 4])
        ops.append(['w32', gc + T.GC_PARTY + side * 0x20 + 4 * sel, mid])
        for st_, c2 in ((0, 0), (1, 0), (1, 3), (2, 0), (2, 1), (10, 0), (0x14, 0), (0x15, 2), (3, 0)):
            for scr in ('ability', 'job'):
                ops += [['w32', mc + S.MN_STATE, st_], ['w32', mc + SI.MN_CUR2, c2], ['w32', mc + SI.MN_CUR, mid % 3],
                        [scr]]
    case['state']['world'] = M.encode(mem)
    case['args']['ops'] = ops
    return case


def jobs_op(o, op, g, gc, max_ins):
    done, v = _common_op(o, op, g, gc, max_ins)
    if done:
        return v
    o.call(o.syms[JSYM[op[0]]], gc + S.MENU, g, max_ins=max_ins)
    return None


def arm_jobs(o, case):
    return _run_ops(o, case, lambda op, g, gc, max_ins: jobs_op(o, op, g, gc, max_ins))




# ------------------------------------------------------------------ the dispatcher and the rest ---
MENU_MODES = (0, 7, 9, 1, 2, 3, 4, 5, 6, 8, 10, 11, 13, 15, 16, 12, 14, -1)
HELP_TEXT = [b'Battle', b'Jobs', b'Items', 'まほう'.encode(), b'A longer help line about the menus', b'', b'Save']


def add_misc_world(r, mem, pool, vt):
    """The help text (+0x7bfd0..), the config widget (+0xc20) with its buttons, the name
    input, the main menu's member widget (+0xc10), the world map: textures with sizes, the
    map table, the player, the places and their list, the place widgets; the event charas."""
    gc = M.GC_BASE
    mc = gc + S.MENU
    m = mem
    old = m.u64(gc + T.GC_SYSMES)                       # the config help reaches string 0x206
    big = pool.alloc(8 * 0x240)
    for k in range(0x240):
        m.w64(big + 8 * k, m.u64(old + 8 * k) if k < 0x200 else pool.cstr(_word(r)))
    m.w64(gc + T.GC_SYSMES, big)
    # help
    ncol = r.choice((0, 3, 8, 12))
    m.w32(gc + SX.GC_HELP_N, ncol)
    counts = pool.alloc(4 * 16)
    cols = pool.alloc(8 * 16)
    for c in range(16):
        n = r.choice((1, 2, 5, 18, 30))
        m.w32(counts + 4 * c, n)
        arr = pool.alloc(8 * (n + 1))
        for k in range(n + 1):
            m.w64(arr + 8 * k, r.choice((0, pool.cstr(r.choice(HELP_TEXT)), pool.cstr(_word(r)))) if k else
                  pool.cstr(r.choice(HELP_TEXT)))
        m.w64(cols + 8 * c, arr)
    m.w64(gc + SX.GC_HELP_COUNTS, counts)
    m.w64(gc + SX.GC_HELP_COLS, cols)
    m.w32(gc + SX.GC_HELP_SMALL, r.choice((0, 2, 7, 11)))
    m.w32(mc + SX.MN_HELP_STATE, r.choice((0, 1, 2, 3)))
    m.w32(mc + SX.MN_HELP_COL, r.choice((0, 1, 2, 7, 11, 13)))
    m.w32(mc + S.L_ROWS, r.choice((0, 3, 17, 30)))
    m.w32(mc + S.L_ROW_H, r.choice((24, 44, 0)))
    m.w32(mc + S.L_VIEW_H, r.choice((200, 300, 0)))
    # config
    w = pool.alloc(0x40)
    head = 0
    ids = [bid for _, _, _, bid in SX.CONFIG_ITEMS] + [lo for lo, _, _, _ in SX.CONFIG_ITEMS] + [0x1c0, 0x1c5]
    its = []
    for k in range(r.choice((0, 4, 12, 20))):
        it = new_widget_item(r, mem, pool, vt, r.choice(('MenuItem', 'JobsMenuButton')), r.choice(ids), gc, depth=1)
        m.w8(it + 0xb4, int(r.random() < 0.15))
        node = pool.alloc(0x18)
        m.w64(node + 0x10, it)
        m.w64(node, head)
        head = node
        its.append(it)
    m.w64(w + W.W_ITEMS, head)
    m.w64(w + 8, r.choice(its + [0]) if its else 0)
    m.w64(mc + 0xc20, r.choice((w, w, 0)))
    m.w32(mc + SI.MN_CUR, r.randrange(6))
    # name input
    m.w64(mc + SX.MN_NAME_MSG, pool.cstr(r.choice(HELP_TEXT)))
    nm = _cut_utf8(_word(r), 0x30)
    m.write(mc + SX.MN_NAME, nm + b'\0')
    # the main menu's members (the target window's shape)
    m.w64(mc + 0xc10, target_window_full(r, mem, pool, vt) if r.random() < 0.7 else 0)
    m.w64(mc + 0xc18, 0)
    # the world map
    texs = pool.alloc(D.TEX_SIZE * 16)
    m.w64(gc + D.GC_TEXMAN, texs)
    m.w32(gc + D.GC_TEXMAN + 8, r.choice((16, 16, 4)))
    for k in range(16):
        m.w32(texs + D.TEX_SIZE * k + 0x38, r.choice((256, 512, 1024)))
        m.w32(texs + D.TEX_SIZE * k + 0x3c, r.choice((256, 512, 384)))
    info = pool.alloc(0x200)
    for k in range(0x200):
        m.w8(info + k, r.getrandbits(8))
    m.w64(gc + SX.GC_MAP_INFO, info)
    pl = pool.alloc(0x20)
    m.w32(pl + 0xc, r.randrange(256))
    m.w32(pl + 0x10, r.randrange(256))
    m.w64(gc + SX.GC_PLAYER, pl)
    np_ = r.choice((0, 3, 10))
    places = pool.alloc(0x20 * max(1, np_))
    for k in range(np_):
        e = places + 0x20 * k
        m.w8(e, r.choice((0, 1, 1)))
        m.w32(e + 4, r.choice((2, 3, 2, -1, 0)))
        m.w32(e + 0xc, r.randrange(256))
        m.w32(e + 0x10, r.randrange(256))
    m.w64(mc + 0xc40, places)
    m.w32(mc + 0xc4c, np_)
    m.w32(mc + 0xc48, r.choice((0, 1, 2)))
    m.w32(mc + 0xc50, r.choice((256, 128, 200)))
    m.w32(mc + 0xc54, r.choice((256, 128, 200)))
    for off, ch in ((0xc58, (0.0, -20.5, 12.0)), (0xc5c, (0.0, 8.0, -3.25)), (0xc60, (1.0, 0.5, 2.0, 3.0)),
                    (0xc64, (1.0, 0.75, 2.0, 3.0))):
        m.wf32(mc + off, r.choice(ch))
    lc = pool.alloc(0x110)
    m.w32(lc + 0xf8, r.choice((-1, 0, 1, 2, 9)))
    m.w32(lc + 0xc0, r.choice((0, 3, 10)))
    ents = pool.alloc(0x18 * 10)
    for k in range(10):
        m.w32(ents + 0x18 * k + 0x10, r.choice((0, 1, 2, -1, k)))
    m.w64(lc + 0xc8, ents)
    m.w64(mc + 0xc38, r.choice((lc, lc, 0)))
    for off in (0xc28, 0xc30):
        ww = pool.alloc(0x40)
        nd = pool.alloc(0x18)
        m.w64(nd + 0x10, new_widget_item(r, mem, pool, vt, r.choice(('JobsMenuListControl', 'JobsMenuButton', 'MenuItem')), 0,
                                         gc, depth=1))
        m.w64(ww + W.W_ITEMS, nd if r.random() < 0.8 else 0)
        m.w64(mc + off, ww)
    tab = pool.alloc(0x40)
    for k in range(8):
        if r.random() < 0.7:
            c = pool.alloc(0x20)
            m.w32(c + 0xc, r.randrange(256))
            m.w32(c + 0x10, r.randrange(256))
            m.w64(tab + 8 * k, c)
    return tab


def target_window_full(r, mem, pool, vt):
    """A member list with all eight rows present (``DrawMenuItemCtrl`` fills them unchecked)."""
    while True:
        w = target_window(r, mem, pool, vt)
        lc = mem.u64(mem.u64(w + W.W_ITEMS) + 0x10)
        tab = mem.u64(lc + 0xb0)
        if all(mem.u64(tab + 8 * k) for k in range(8)):
            return w


def gen_misc(r):
    st = TO._text_state(r)
    st.pop('gc', None)
    st['gfx'] = TO._field_gfx(r)
    mem, pool = build_world(r)
    add_layout_world(r, mem, pool, n_rec=0x230, screen=True)
    add_menu_world(r, mem, pool)
    vt = []
    k = r.random()
    mode = r.choice(MENU_MODES)
    add_item_world(r, mem, pool, 'magic' if mode == 4 else 'item', vt)
    add_job_world(r, mem, pool)
    tab = add_misc_world(r, mem, pool, vt)
    add_shop_world(r, mem, pool)
    sane_records(r, mem)
    gc = M.GC_BASE
    mc = gc + S.MENU
    st['world'] = M.encode(mem)
    st['vtables'] = vt
    st['syn'] = {'ref': r.getrandbits(16), 'bsc': r.getrandbits(16), 'save': r.getrandbits(1), 'tele': r.getrandbits(1),
                 'icon': r.getrandbits(16), 'flag': r.getrandbits(16), 'show': r.getrandbits(16), 'charas': tab}
    st['globals'] = {'g_ActivePartyCount': [4, r.choice((0, 1, 3, 5, 8))], 'g_IsE3Mode': [1, r.choice((0, 0, 1))],
                     's_ListRowCountAdj': [4, r.choice((0, 0, 1, 2, -1, -6))]}
    body = []
    for _ in range(r.choice((1, 2, 3))):
        if k < 0.45:
            body += [['w32', mc + S.MN_MODE, mode], ['w32', mc + S.MN_PHASE, r.choice((0, 1, 2, 3))],
                     ['w32', mc + S.MN_PHASE_T, r.choice((0, 1, 3, 5, 9, -2))], ['menu']]
            if mode in (3, 4, 5, 1, 2):
                body.insert(-1, ['w32', mc + S.MN_STATE, r.choice((0, 1, 2, 3, 5, 6, 10))])
        else:
            op = r.choice(('config', 'name', 'wmap', 'ictrl', 'hcol', 'hpage', 'help', 'wmap'))
            if op == 'ictrl':
                body.append(['ictrl', r.choice((0, 0, 1, 2, 3, -1))])
            else:
                body.append([op])
            if op == 'wmap' and r.random() < 0.5:
                body.insert(-1, ['frame', r.getrandbits(32)])
    ops = list(body)
    for _ in range(r.choice((1, 1, 2))):
        ops.append(['sync', 1])
        ops += [list(op) for op in body]
    return {'case': 'misc', 'state': st, 'args': {'ops': ops}}


def edge_misc(r):
    """Every menu mode through the dispatcher (both fades), the config buttons lit from each
    row's range and its button, the world map with the chosen place on and off the blink,
    the help column / page states, the member widget."""
    case = gen_misc(r)
    mem = M.decode(case['state']['world'])
    gc = M.GC_BASE
    mc = gc + S.MENU
    for k in range(64):                                 # list entries valid as spells and items
        mem.w32(gc + SI.GC_LIST + 4 * k, k % 31 + 1)
    mem.w32(gc + SI.GC_LIST_N, 12)
    ops = []
    for mode in (0, 7, 9, 1, 2, 3, 4, 5, 6, 8, 10, 11, 13, 15, 16, 12):
        for ph, t in ((0, 2), (2, 3), (1, 0)):
            ops += [['w32', mc + S.MN_MODE, mode], ['w32', mc + S.MN_PHASE, ph], ['w32', mc + S.MN_PHASE_T, t],
                    ['w32', mc + S.MN_STATE, (0, 1, 2)[t % 3]], ['menu']]
    w = mem.u64(mc + 0xc20)
    vt = case['state']['vtables']
    if w:
        its = list(W.items(mem, mem.u64(w + W.W_ITEMS)))
        for k, it in enumerate(its):
            mem.w32(it + W.I_ID, [bid for _, _, _, bid in SX.CONFIG_ITEMS][k % 12])
        for k, it in enumerate(its[:12]):
            for cur_id in ((SX.CONFIG_ITEMS[k][0]), SX.CONFIG_ITEMS[k][3], 0x1c0, 0x999):
                ops += [['w32', it + W.I_ID, cur_id], ['w8', it + 0xb4, k & 1]]
                ops += [['w32', w + 8, it & 0xffffffff], ['w32', w + 12, it >> 32], ['config']]
    places = mem.u64(mc + 0xc40)
    n = mem.s32(mc + 0xc4c)
    lc = mem.u64(mc + 0xc38)
    if n and lc:
        ents = mem.u64(lc + 0xc8)
        for k in range(min(n, 3)):
            e = places + 0x20 * k
            mem.w8(e, 1)
            mem.w32(e + 4, 2)
            mem.w32(mc + 0xc48, 0)
            for f in (0, 8, 24, 30, 60):
                ops += [['w32', lc + 0xf8, 0], ['w32', lc + 0xc0, 3], ['w32', ents + 0x10, k], ['frame', f], ['wmap']]
    for st_ in (0, 2, 3):
        ops += [['w32', mc + SX.MN_HELP_STATE, st_], ['help']]
    ops += [['ictrl', 0], ['ictrl', 1]]
    case['state']['world'] = M.encode(mem)
    case['args']['ops'] = ops
    return case


def misc_op(o, op, g, gc, max_ins):
    done, v = _common_op(o, op, g, gc, max_ins)
    if done:
        return v
    if op[0] == 'ictrl':
        o.call(o.syms[XSYM['ictrl']], gc + S.MENU, g, op[1], max_ins=max_ins)
    else:
        o.call(o.syms[XSYM[op[0]]], gc + S.MENU, g, max_ins=max_ins)
    return None


def arm_misc(o, case):
    return _run_ops(o, case, lambda op, g, gc, max_ins: misc_op(o, op, g, gc, max_ins))




# ------------------------------------------------------------------ the shop ---
def add_shop_world(r, mem, pool, kind=None):
    """The shop's stock, kind and name (a field message), prices, the counts and marks, the
    learnt-spell bits, the sell grid's columns."""
    gc = M.GC_BASE
    mc = gc + S.MENU
    m = mem
    kind = r.choice((0, 0, 1)) if kind is None else kind
    m.w32(gc + SH.GC_SHOP_KIND, kind)
    n = r.choice((0, 1, 4, 8, 12))
    m.w32(gc + SH.GC_SHOP_N, n)
    for k in range(16):
        m.w32(gc + SH.GC_SHOP + 4 * k, r.randrange(1, 32) if kind else r.randrange(1, T.ITEM_COUNT))
    msgs = pool.alloc(8 * 16)
    for k in range(16):
        m.w64(msgs + 8 * k, pool.cstr(r.choice((b'Weapon Shop', 'まほうや'.encode(), b'<cha1> & Co.', _word(r)))))
    m.w64(gc + SH.GC_FIELD + 0x380, msgs)
    m.w32(gc + SH.GC_SHOP_NAME, r.randrange(16))
    for i in range(T.ITEM_COUNT):
        m.w32(gc + T.GC_ITEMS + i * T.ITEM_SIZE + 0x14, r.choice((0, 1, 10, 999, 65000, r.randrange(5000))))
    mag = m.u64(gc + T.GC_MAGIC)
    for k in range(32):
        m.w32(mag + 0x58 * k + 0x14, r.choice((0, 50, 1200, r.randrange(9999))))
    for k in range(0x40):
        m.w8(gc + 0x21494 + k, r.getrandbits(8))
    for off, v in ((0x24, r.randrange(max(1, n) + 2)), (0x28, r.choice((1, 2, 99))), (0x2c, r.choice((1, 2, 3, 5, 7, -1) if r.random() < 0.2 else (1, 2, 3, 5, 7))),
                   (0x30, r.choice((0, 50, 99999))), (0x2fc, r.choice((0, 1, 3))), (0x304, r.randrange(1, T.ITEM_COUNT)),
                   (S.MN_CURSOR, r.choice((0, 1)))):
        m.w32(mc + off, v)
    for k in range(8):
        m.w32(mc + 0x2dc + 4 * k, r.choice((0, 1, 2, 3, 4, 5)))
    for off in (0x300, 0x302):
        m.w8(mc + off, r.choice((0, 1)))
    m.w8(mc + 0x303, int(r.random() < 0.15))
    m.w32(mc + S.L_ID_STEP, r.choice((0, 1, 2, 3)))
    m.w32(gc + SI.GC_LIST_KIND, r.choice((4, 5, 4, 2)))


SHOP_STATES = (0, 0, 2, 3, 4, 5, 6, 6, 7, 8, 1, 9, -1)


def gen_shop(r):
    st = TO._text_state(r)
    st.pop('gc', None)
    st['gfx'] = TO._field_gfx(r)
    mem, pool = build_world(r)
    add_layout_world(r, mem, pool, n_rec=0x230, screen=True)
    add_menu_world(r, mem, pool)
    vt = []
    add_item_world(r, mem, pool, 'item', vt)
    add_shop_world(r, mem, pool)
    sane_records(r, mem)
    mc = M.GC_BASE + S.MENU
    st['world'] = M.encode(mem)
    st['vtables'] = vt
    st['syn'] = {'ref': r.getrandbits(16), 'bsc': r.getrandbits(16)}
    st['globals'] = {'g_ActivePartyCount': [4, r.choice((0, 1, 3, 5, 8))]}
    body = []
    for _ in range(r.choice((1, 2, 3))):
        if r.random() < 0.7:
            body += [['w32', mc + S.MN_STATE, r.choice(SHOP_STATES)], ['shop']]
        else:
            body += [['w32', mc + S.MN_STATE, r.choice(SHOP_STATES)], [r.choice(tuple(HSYM))]]
        if r.random() < 0.3:
            body.insert(-1, ['w32', mc + S.MN_FRAME, r.getrandbits(32)])
    ops = list(body)
    for _ in range(r.choice((1, 1, 2))):
        ops.append(['sync', 1])
        ops += [list(op) for op in body]
    return {'case': 'shop', 'state': st, 'args': {'ops': ops}}


def edge_shop(r):
    """Both shop kinds in every state, the sell grid at each column count, the marks on each
    frame phase (negative frames too)."""
    case = gen_shop(r)
    mem = M.decode(case['state']['world'])
    gc = M.GC_BASE
    mc = gc + S.MENU
    mem.w32(gc + SH.GC_SHOP_N, 8)
    for k in range(8):
        mem.w32(mc + 0x2dc + 4 * k, k % 5)
    ops = []
    for kind in (0, 1):
        for k in range(16):
            ops.append(['w32', gc + SH.GC_SHOP + 4 * k, (k % 31 + 1) if kind else (k * 37 % 0x27f + 1)])
        ops.append(['w32', gc + SH.GC_SHOP_KIND, kind])
        for st_ in range(-1, 10):
            for cur in (0, 1):
                ops += [['w32', mc + S.MN_STATE, st_], ['w32', mc + S.MN_CURSOR, cur], ['w8', mc + 0x300, cur],
                        ['w8', mc + 0x302, 1 - cur], ['shop']]
    for cols in (0, 1, 2, 3):
        ops += [['w32', mc + S.L_ID_STEP, cols], ['w32', mc + S.MN_STATE, 6], ['seal']]
    for f in (0, 3, 5, 0xfffffffd, 0xfffffff9, 0xfffffffb):
        ops += [['w32', mc + S.MN_FRAME, f], ['chara']]
    side = mem.s32(gc + T.GC_PARTY_SIDE)
    for k, (it, typ, fl) in enumerate(((1, 5, 0), (2, 0xf, 0x10), (3, 0x18, 0), (5, 1, 0x10), (7, 0x17, 0), (9, 0, 0))):
        a = gc + T.GC_ITEMS + it * T.ITEM_SIZE
        mem.w8(a + 0x10, typ)
        mem.w16(a + 0x26, fl)
        mb = gc + T.GC_MEMBERS + mem.s32(gc + T.GC_PARTY + side * 0x20) * T.MEMBER_SIZE
        mem.w16(mb + 0x4e + 2 * (k % 5), it)
        for st_ in (6, 7):
            ops += [['w32', mc + 0x2c, it], ['w32', mc + S.MN_STATE, st_], ['eseal'], ['info'], ['tmsg']]
    case['state']['world'] = M.encode(mem)
    case['args']['ops'] = ops
    return case


def shop_op(o, op, g, gc, max_ins):
    done, v = _common_op(o, op, g, gc, max_ins)
    if done:
        return v
    o.call(o.syms[HSYM[op[0]]], gc + S.MENU, g, max_ins=max_ins)
    return None


def arm_shop(o, case):
    return _run_ops(o, case, lambda op, g, gc, max_ins: shop_op(o, op, g, gc, max_ins))




# ------------------------------------------------------------------ save / load, title, dialogs ---
def add_save_world(r, mem, pool, vt):
    """The save scene's words, fifteen slot headers with their parties and sprite controllers,
    the leaders' names, the dialogs, the digit input, the title's state."""
    gc = M.GC_BASE
    mc = gc + S.MENU
    m = mem
    for off, v in ((SV.GC_SAVE_PURPOSE, r.choice((0, 1, 5, 2, 3, 4))), (SV.GC_SAVE_STATE, r.choice((0, 1, 5, 2, 10, 0x15, 7))),
                   (SV.GC_SAVE_CUR, r.randrange(15)), (SV.GC_SAVE_SRC, r.randrange(15)),
                   (SV.GC_SAVE_FADE, r.choice((0, 1, 2))), (SV.GC_SAVE_FADE_T, r.choice((0, 3, 7, 9))),
                   (0x17568, r.choice((0, 1)))):
        m.w32(gc + off, v)
    m.w32(mc + S.L_SCROLL, r.choice((0, 0, 30, 88, 400)))
    m.w32(mc + S.L_VIEW_H, r.choice((300, 0x158)))
    for k in range(15):
        h = gc + SV.GC_SLOTS + SV.SLOT_SIZE * k
        m.w32(h, r.choice((0, 1, 1)))
        m.w32(h + 4, r.choice((0, 59, 3600, 359999, r.randrange(400000))))
        m.w32(h + 8, r.choice((0, 12, 99999)))
        m.w32(h + 0x10, r.choice((0, 1, 2, 3, 11, 20)))
        m.w32(h + 0x14, r.choice((0, 1, 2, 3)))
        m.w8(h + 0x24, r.getrandbits(3))
        party = gc + SV.GC_SLOT_PARTY + SV.SLOT_PARTY_SIZE * k
        for i in range(8):
            p = party + i * T.MEMBER_SIZE
            if r.random() < 0.6:
                src = gc + T.GC_MEMBERS + T.MEMBER_SIZE * r.randrange(8)
                m.write(p, m.read(src, T.MEMBER_SIZE))
            m.w8(p + 0x30, r.choice((0, 1, 0xff, 2)))
    for c in range(15 * 8):
        a = gc + SV.GC_SLOT_ANIMS + c * SV.ANIM_SIZE
        m.w32(a + 0xb0, r.choice((0, 1, 1)))
    names = pool.alloc(8 * 4)
    for k in range(4):
        m.w64(names + 8 * k, pool.cstr(_word(r)))
    m.w64(gc + SV.GC_NAMES, names)
    m.w64(gc + 0x7bf90, build_widget(r, mem, pool, vt, rows=False) if r.random() < 0.5 else 0)
    # dialogs
    m.w8(gc + 0x4df14, r.choice((0, 1)))
    m.w32(gc + 0x4def4, r.choice((0, 1, 2)))
    m.w64(gc + 0x4df00, r.choice((0, pool.cstr(r.choice(HELP_TEXT)))))
    m.w64(gc + 0x4df08, r.choice((0, pool.cstr(r.choice(DESCS)), pool.cstr(_word(r)))))
    m.w64(gc + 0x4dee8, build_widget(r, mem, pool, vt, rows=False) if r.random() < 0.6 else 0)
    n = r.choice((0, 1, 4, 8))
    m.w32(gc + 0x7bfa8, n)
    m.w32(gc + 0x7bfac, r.randrange(max(1, n)))
    for k in range(8):
        m.w32(gc + 0x7bfb0 + 4 * k, r.choice((0, 7, 9, r.randrange(10))))
    # the title
    efc = pool.alloc(0x80)
    m.w32(efc + 0x50, r.choice((0, 10, 100)))
    m.wf32(efc + 0x34, r.choice((0.0, 50.0, 200.0)))
    m.w64(gc + 0x169f0, efc)
    m.wf32(gc + 0x169f8, r.choice((0.0, 10.5, -4.0)))
    m.wf32(gc + 0x169fc, r.choice((0.0, 3.0)))
    m.w32(gc + 0x16a00, r.getrandbits(32))
    m.w32(gc + 0x16a08, r.choice((0, 5, 20, 40)))
    m.w32(gc + 0x169e4, r.choice((0, 10, 30, 60)))
    m.w32(gc + 0x17634, r.choice((0, 1, 1, 2, 3, 4, 10, 11, 0x3e9, 2000, 12)))
    m.w32(gc + 0x1764c, r.choice((0, 3, 9)))
    w = build_widget(r, mem, pool, vt, rows=False, n=r.choice((1, 2, 3)))
    m.w64(gc + 0x169e8, r.choice((w, w, 0)))
    m.w32(gc + 0x16a0c, r.choice((-1, 0, 1, 2)))
    m.w64(gc + 0x16a10, build_widget(r, mem, pool, vt, rows=False))
    texs = pool.alloc(D.TEX_SIZE * 8)
    m.w64(gc + D.GC_TEXMAN, texs)
    m.w32(gc + D.GC_TEXMAN + 8, 8)


def gen_save(r):
    st = TO._text_state(r)
    st.pop('gc', None)
    st['gfx'] = TO._field_gfx(r)
    mem, pool = build_world(r)
    add_layout_world(r, mem, pool, n_rec=0x230, screen=True)
    add_menu_world(r, mem, pool)
    vt = []
    add_save_world(r, mem, pool, vt)
    sane_records(r, mem)
    st['world'] = M.encode(mem)
    st['vtables'] = vt
    st['syn'] = {'ref': r.getrandbits(16), 'bsc': r.getrandbits(16), 'icon': r.getrandbits(16), 'slots': r.getrandbits(16)}
    st['globals'] = {'g_ActivePartyCount': [4, r.choice((1, 3, 5, 8))]}
    st['so_strings'] = {'0x71b26': r.choice(('Load failed.'.encode(), 'よみこみエラー'.encode(), b'X')).hex()}
    gc = M.GC_BASE
    body = []
    for _ in range(r.choice((1, 2, 3))):
        k = r.random()
        if k < 0.35:
            body += [['w32', gc + SV.GC_SAVE_STATE, r.choice(SV.SAVE_LIST_STATES + SV.SAVE_INFO_STATES + (7, 99))],
                     ['scene']]
        elif k < 0.45:
            body.append(['slot', r.randrange(15), r.choice((0, 1))])
        elif k < 0.55:
            body.append(['info', r.randrange(15)])
        elif k < 0.6:
            body.append(['icon', r.randrange(4), r.randint(0, 600), r.randint(0, 380)])
        elif k < 0.7:
            body.append(['dialog'])
        elif k < 0.75:
            body.append(['input'])
        elif k < 0.92:
            body += [['w32', gc + 0x17634, r.choice((0, 1, 1, 2, 3, 4, 10, 11, 0x3e9, 2000, 12))], ['title']]
        else:
            kind = r.choice(('spr6', 'spr5', 'spr4', 'spr3'))
            args = [r.randrange(8), r.randint(0, 600), r.randint(0, 380)]
            if kind in ('spr6', 'spr5'):
                args += [r.choice((0, 1)), r.choice((0xff, 0x80))]
            if kind in ('spr6', 'spr4'):
                args.append(r.choice((0, 1)))
            body.append([kind] + args)
        if r.random() < 0.3:
            body.insert(-1, ['frame', r.getrandbits(32)])
    ops = list(body)
    for _ in range(r.choice((1, 1, 2))):
        ops.append(['sync', 1])
        ops += [list(op) for op in body]
    return {'case': 'save', 'state': st, 'args': {'ops': ops}}


def edge_save(r):
    """The title in every state (and frame phase), each slot with the copy source and cursor
    on it in every purpose, the info screen per purpose and state, both dialog kinds."""
    case = gen_save(r)
    gc = M.GC_BASE
    ops = []
    for stt in (0, 1, 2, 3, 4, 10, 11, 12, 0x3e9, 2000, 7):
        for f in (0, 25, 7):
            ops += [['w32', gc + 0x17634, stt], ['frame', f], ['title']]
    for purpose in (0, 1, 5, 2, 3, 4):
        ops += [['w32', gc + SV.GC_SAVE_PURPOSE, purpose], ['w32', gc + SV.GC_SAVE_STATE, 5],
                ['w32', gc + SV.GC_SAVE_SRC, 2], ['w32', gc + SV.GC_SAVE_CUR, 2], ['list']]
        for stt in (2, 0x15, 10):
            ops += [['w32', gc + SV.GC_SAVE_STATE, stt], ['info', 2]]
    for k in range(15):
        ops += [['w32', gc + SV.GC_SLOTS + SV.SLOT_SIZE * k, 1], ['slot', k, 1], ['slot', k, 0]]
    for kind in (0, 1):
        ops += [['w32', gc + 0x4def4, kind], ['w8', gc + 0x4df14, kind], ['dialog']]
    case['args']['ops'] = ops
    return case


def save_op(o, op, g, gc, max_ins):
    done, v = _common_op(o, op, g, gc, max_ins)
    if done:
        return v
    k, a = op[0], op[1:]
    sym = o.syms[VSYM[k]]
    if k == 'list':
        o.call(sym, gc, max_ins=max_ins)
    elif k == 'slot':
        return o.call(sym, gc, *a, max_ins=max_ins) & 1
    elif k in ('spr6', 'spr5', 'spr4', 'spr3'):
        o.call(sym, gc, *a, max_ins=max_ins)
    else:
        o.call(sym, gc, g, *a, max_ins=max_ins)
    return None


def arm_save(o, case):
    return _run_ops(o, case, lambda op, g, gc, max_ins: save_op(o, op, g, gc, max_ins))


# ======================================================================= driver ===
GEN = {'token': gen_token, 'layout': gen_layout, 'screen': gen_screen, 'items': gen_items, 'widget': gen_widget,
       'jobs': gen_jobs, 'misc': gen_misc, 'shop': gen_shop,
       'save': gen_save}
ARM = {'token': arm_token, 'layout': arm_layout, 'screen': arm_screen, 'items': arm_items, 'widget': arm_widget,
       'jobs': arm_jobs, 'misc': arm_misc, 'shop': arm_shop,
       'save': arm_save}
EDGES = {'token': (edge_token_member,), 'layout': (edge_layout,), 'screen': (edge_screen,),
         'items': (edge_items_a, edge_items_b), 'widget': (edge_widget,),
         'jobs': (edge_jobs,), 'misc': (edge_misc,), 'shop': (edge_shop,),
         'save': (edge_save,)}
EXPORT_N = {'token': 70, 'layout': 56, 'screen': 36, 'items': 36, 'widget': 36, 'jobs': 36, 'misc': 28, 'shop': 36,
            'save': 36}
HANDLERS = {'layout': layout_op, 'screen': screen_op, 'items': items_op, 'widget': widget_op, 'jobs': jobs_op, 'misc': misc_op, 'shop': shop_op, 'save': save_op}


def run(o, case):
    return ARM[case['case']](o, case), MV.model_vector(case)


def _diff_keys(got, exp):
    out = {}
    for k in set(got) | set(exp):
        if got.get(k) != exp.get(k):
            a, b = got.get(k), exp.get(k)
            if isinstance(a, list) and isinstance(b, list):
                i = next((j for j in range(min(len(a), len(b))) if a[j] != b[j]), min(len(a), len(b)))
                out[k] = (i, a[i:i + 2], b[i:i + 2], len(a), len(b))
            else:
                out[k] = (str(a)[:400], str(b)[:400])
    return out


RETAIL_BASE = M.WORLD_BASE + 0x0100_0000             # a free part of the world for --retail-layout


def retail_layout(case, path):
    """Point the case's GameClass at the game's own ``layout.dat`` (mapped at RETAIL_BASE) —
    both sides run on it; such a case is never exported."""
    with open(path, 'rb') as fh:
        lay = fh.read()
    st = case.get('state') or {}
    if 'world' not in st:
        return
    mem = M.decode(st['world'])
    mem.map(RETAIL_BASE, lay + bytes(64))
    mem.w64(M.GC_BASE + D.GC_LAYOUT, RETAIL_BASE)
    st['world'] = M.encode(mem)


def cmd_diff(o, a):
    fams = a.family.split(',') if a.family else list(GEN)
    bad = 0
    for fam in fams:
        r = random.Random(f'{a.seed}:{fam}')
        edges = [f(random.Random(f'{a.seed}:{fam}:edge{k}')) for k, f in enumerate(EDGES.get(fam, ()))]
        n = a.n + len(edges)
        ok, first = 0, None
        for i in range(n):
            case = GEN[fam](r) if i < a.n else edges[i - a.n]
            if getattr(a, 'retail_layout', None):
                retail_layout(case, a.retail_layout)
            got, exp = run(o, case)
            got, exp = json.loads(json.dumps(got)), json.loads(json.dumps(exp))
            if got == exp:
                ok += 1
            elif first is None:
                first = (i, _diff_keys(got, exp), case['args']['ops'][:40] if a.show else None)
        bad += n - ok
        print(f'{fam:10s} {ok}/{n} match' + (f' ({len(edges)} edge cases)' if edges else ''))
        if first:
            print('   first:', first)
    return bad


def cmd_export(o, a):
    with open(a.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': MV.SCHEMA,
           'about': 'Synthetic GameClass worlds (members, jobs, items, abilities, magic, system strings, '
                    'user slots, tables), fonts and graphics states + what the ORIGINAL FFD Android menu-text '
                    'routines do (libjniproxy.so arm64 under Unicorn, tools/menutext_oracle.py): return '
                    'values, the world bytes they change, GL calls (windows, icons, sprites and images as '
                    'recorded calls), the JNI calls; an output over 16000 JSON characters is stored as '
                    '{"sha256", "n"} of its canonical JSON. No game data. Replay: '
                    'ffd.menus.text_vectors.replay, tests/test_menu_text.py.',
           'so_sha256': sha, 'seed': a.seed, 'vectors': []}
    fams = a.family.split(',') if a.family else list(GEN)
    bad = []
    for fam in fams:
        r = random.Random(f'{a.seed}:{fam}')
        edges = [f(random.Random(f'{a.seed}:{fam}:edge{k}')) for k, f in enumerate(EDGES.get(fam, ()))]
        for i in range(EXPORT_N[fam] + len(edges)):
            case = GEN[fam](r) if i < EXPORT_N[fam] else edges[i - EXPORT_N[fam]]
            got, exp = run(o, case)
            got = json.loads(json.dumps(got))
            if got != json.loads(json.dumps(exp)):
                bad.append((fam, i, list(_diff_keys(got, json.loads(json.dumps(exp))))))
                print('DISAGREE', bad[-1], flush=True)
                continue
            case['expect'] = MV.compact(got)
            ok, _ = MV.replay(json.loads(json.dumps(case)))
            if not ok:
                bad.append((fam, i, 'replay'))
                print('REPLAY', bad[-1], flush=True)
                continue
            out['vectors'].append(case)
        print(fam, 'done', flush=True)
    if bad:
        raise SystemExit(f'{len(bad)} cases disagree: {bad}')
    if a.family and os.path.isfile(a.out):
        with open(a.out) as fh:
            old = json.load(fh)
        keep = [v for v in old['vectors'] if v['case'] not in fams]
        order = {f: i for i, f in enumerate(GEN)}
        out['vectors'] = sorted(keep + out['vectors'], key=lambda v: order[v['case']])
    with open(a.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {a.out}: {len(out['vectors'])} vectors")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    d = sub.add_parser('diff')
    d.add_argument('--n', type=int, default=100)
    d.add_argument('--family', default='')
    d.add_argument('--seed', default='20261102')
    d.add_argument('--show', action='store_true')
    d.add_argument('--retail-layout', default=None, metavar='LAYOUT_DAT',
                   help="the game's own layout.dat in place of each case's synthetic table (a diff-only "
                        "check: nothing is stored)")
    e = sub.add_parser('export-vectors')
    e.add_argument('--out', default=FIXTURE)
    e.add_argument('--family', default='')
    e.add_argument('--seed', default='20261102')
    a = ap.parse_args(argv)
    if not HAVE_DEPS:
        print('needs unicorn + pyelftools')
        return 2
    o = MenuTextOracle(a.so)
    return {'diff': cmd_diff, 'export-vectors': cmd_export}[a.cmd](o, a) or 0


if __name__ == '__main__':
    sys.exit(main())
