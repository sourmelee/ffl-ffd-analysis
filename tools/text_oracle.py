#!/usr/bin/env python3
"""text_oracle.py — the ORIGINAL text routines of FFD Android (``MtxFont``, the
``MtxGraphics3D`` / ``GameClass`` string routines and the ``FieldClass`` text pieces) under
emulation, every OpenGL ES call and every JNI call logged, diffed against ``ffd/text/font.py``,
``ffd/text/layout.py`` and ``ffd/text/field_text.py``.

The font is the engine's own: ``MtxFont::Create`` / ``SetSize`` / the glyph cache / the atlas
/ ``DrawString`` / ``DrawStringR`` run natively; **Java is synthetic** — ``getFontHeight`` and
``drawFont`` (a glyph's advance, height and square alpha bitmap) come from
:class:`ffd.text.vectors.SynthFont`, seeded per case, so no system font is involved.  The same
object feeds the model.  ``operator new`` / ``_MALLOC`` / ``memset`` / ``memcpy`` / ``strlen``
/ ``strcpy`` / ``strstr`` / ``__strcat_chk`` / ``__vsprintf_chk`` / ``__memcpy_chk`` are
implemented; ``glTexImage2D`` records a digest of the atlas; window and icon images
(``GameClass::DrawWindow`` / ``DrawIcon`` / ``GetIconSize``, ``MenuWidget::Draw``) are recorded
calls; ``GetSystemMessage`` / ``GetMoney`` / ``GetSin`` return synthetic values.

* ``utf8`` — ``GetUTF8Size`` / ``GetUTF8Char`` / ``PointerOfIndex_MLS`` / ``CharAt_MLS`` /
  ``Length_MLS`` / ``CalcWordEnd`` (every language type) on random UTF-8, invalid bytes too;
* ``font`` — programs over one ``MtxFont``: ``Create``, ``SetSize``, glyph lookups,
  ``Sync``, ``GetStringWidth``, ``DrawString`` (drawn and not, the shadow), ``DrawStringR`` /
  ``GetStringSizeR`` (wrap widths, newlines, languages), ``SetLanguageType``, with more than
  200 glyphs (the LRU evicts) and full queues; the state after (fields, height cache, queue,
  LRU and free lists, every node, the atlas digest) and the JNI calls;
* ``gfx`` — ``MtxGraphics3D::DrawString`` / ``DrawStringR`` / ``GetStringWidth`` /
  ``GetStringWidthR`` / ``GetStringHeightR`` / ``GetFontSize`` / ``GetFontViewSize`` /
  ``DrawNumberString`` on random matrices, viewports and alignments, over two or three frames
  (a ``Sync`` between, as the game draws);
* ``game`` — ``GameClass`` ``DrawString`` ×2, ``drawString``, ``stringWidth``,
  ``GetStringWidth``, ``DrawStringMultiLine`` ×2, ``DrawValueString``, ``DrawFrameString``,
  ``DrawPlayTime``, the colour routines, ``IsSmallFontUseLanguage``, ``CalcStrLineCount``,
  ``CreateStrParseMessage``, ``MenuClass::GetNumberString``;
* ``field`` — ``FieldClass`` ``SetMessage`` (the message wrapped into lines; the text and the
  speaker synthetic), ``DrawMessage`` / ``Name`` / ``Text`` / ``Icon`` / ``Window`` /
  ``Select``, ``GetMessageWindowStartY``, ``DrawMapName`` (``MesCut``, ``GetMapName``),
  ``DrawMoneyWindow``, ``DrawTimer``, ``DrawSentence`` on random words, strings and scissor
  setups.

Besides the random cases each family has fixed edge cases (``EDGES``, run after them by
``diff`` and exported with them): lead-byte boundaries and French word ends, a full glyph queue
and cache, the 0x40- and 0x80-byte buffers, every alignment and animation phase boundary.

No game data: every string and glyph is synthetic.

    python tools/text_oracle.py diff [--n N] [--family F] [--seed S]
    python tools/text_oracle.py export-vectors [--out FILE]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from arm_harness import DEFAULT_SO, HAVE_DEPS  # noqa: E402
from ffd.effects.keyframe import f32  # noqa: E402
from ffd.images import graphics3d as G  # noqa: E402
from ffd.text import font as F  # noqa: E402
from ffd.text.vectors import (TEX_NAME, SynthFont, _syn_sin, model_field, model_font, model_script,  # noqa: E402
                              model_text, model_utf8)

FONT = '_ZN7MtxFont'
SYM = {
    'create': FONT + '6CreateEi', 'setsize': FONT + '7SetSizeEib', 'init': FONT + '4InitEv',
    'glyph': FONT + '15GetUniCharGlyphEi', 'cwidth': FONT + '15GetUniCharWidthEi',
    'mkglyph': FONT + '18CreateUniCharGlyphEii', 'sync': FONT + '4SyncEb',
    'check': FONT + '22CheckStringGlyphEnableEPKcib', 'draw5': FONT + '10DrawStringEPKciiib',
    'draw4': FONT + '10DrawStringEPKciii', 'width': FONT + '14GetStringWidthEPKc',
    'drawr': FONT + '11DrawStringREPKciiibRiS2_iPiPS1_', 'drawr5': FONT + '11DrawStringREPKciiii',
    'sizer': FONT + '14GetStringSizeREPKcRiS2_iPiPS1_', 'lang': FONT + '15SetLanguageTypeEi',
    'initglyph': FONT + '13InitGlyphDataEv', 'freeglyph': FONT + '12GetFreeGlyphEv',
    'u8size': '_Z11GetUTF8SizePKc', 'u8char': '_Z11GetUTF8CharPKc',
    'ptr': '_Z18PointerOfIndex_MLSPci', 'charat': '_Z10CharAt_MLSPci', 'len': '_Z10Length_MLSPKc',
    'wordend': '_Z11CalcWordEndPKci',
}
G3 = '_ZN13MtxGraphics3D'
GC_ = '_ZN9GameClass'
GSYM = {
    'gdraw': G3 + '10DrawStringEPKciii', 'gdrawr': G3 + '11DrawStringREPKciiii',
    'gwidth': G3 + '14GetStringWidthEPKc', 'gwidthr': G3 + '15GetStringWidthREPKci',
    'gheightr': G3 + '16GetStringHeightREPKci', 'gfsize': G3 + '11GetFontSizeEv',
    'gvsize': G3 + '15GetFontViewSizeEv', 'gnum': G3 + '16DrawNumberStringEiiiiib',
    'setcolor': GC_ + '8setColorEi', 'low': GC_ + '10drawStringEPKcii', 'sw': GC_ + '11stringWidthEPKc',
    'getcolor': GC_ + '8GetColorEiiii', 'setcolor2': GC_ + '8SetColorEP13MtxGraphics3Di',
    'setcolor1': GC_ + '8SetColorEi', 'syscolor': GC_ + '14GetSystemColorEi',
    'small': GC_ + '22IsSmallFontUseLanguageEv', 'cdraw4': GC_ + '10DrawStringEPKciii',
    'cdraw': GC_ + '10DrawStringEP13MtxGraphics3DPKciii', 'gsw': GC_ + '14GetStringWidthEPKc',
    'value': GC_ + '15DrawValueStringEiiii', 'frame': GC_ + '15DrawFrameStringEPKciiiii',
    'multi5': GC_ + '19DrawStringMultiLineEPKciiii', 'multi': GC_ + '19DrawStringMultiLineEP13MtxGraphics3DPKciiii',
    'time': GC_ + '12DrawPlayTimeEP13MtxGraphics3Diiib', 'sprintf': GC_ + '8_sprintfEPKcz',
    'parse': GC_ + '21CreateStrParseMessageER7MtxFontPKciPS3_',
    'lines': GC_ + '16CalcStrLineCountER7MtxFontPKci', 'appsw': '_ZN3App11stringWidthEPKc',
}
FC_ = '_ZN10FieldClass'
FSYM = {'message': FC_ + '11DrawMessageEP13MtxGraphics3D', 'mtext': FC_ + '15DrawMessageTextEP13MtxGraphics3Dii',
        'mname': FC_ + '15DrawMessageNameEP13MtxGraphics3Dii', 'micon': FC_ + '15DrawMessageIconEP13MtxGraphics3Dii',
        'mwindow': FC_ + '17DrawMessageWindowEP13MtxGraphics3Dii', 'select': FC_ + '17DrawMessageSelectEP13MtxGraphics3D',
        'starty': FC_ + '22GetMessageWindowStartYEv', 'mapname': FC_ + '11DrawMapNameEP13MtxGraphics3D',
        'money': FC_ + '15DrawMoneyWindowEP13MtxGraphics3D', 'timer': FC_ + '9DrawTimerEP13MtxGraphics3D',
        'sentence': FC_ + '12DrawSentenceEP13MtxGraphics3D', 'setmsg': FC_ + '10SetMessageEiiiiiiibb'}
FNATIVE = tuple(FSYM.values()) + (
    GC_ + '6MesCutEPKcS1_', GC_ + '10GetMapNameEi', '_ZN11SpriteClass8GetFontHEv', FC_ + '15InitMessageInfoEv',
    '_ZN9MenuClass15GetNumberStringEiib', G3 + '10SetScissorEiiii', G3 + '12ResetScissorEv',
    G3 + '8FillRectEiiii')
NATIVE = tuple(SYM.values()) + tuple(GSYM.values()) + FNATIVE + (
    '_ZN7vector43MulER8matrix44', '_ZN7vector3aSERKS_', '_ZN7vector2aSERKS_', '_ZN7vector4aSERKS_',
    G3 + '9PopMatrixEv', G3 + '10PushMatrixEv',
    '_Z13calcUpper2Powi', '_Z9MATH_MINFff', '_Z9MATH_MAXFff', '_Z8MATH_MINii', '_Z8MATH_MAXii',
    '_ZN10MtxTexture10InitializeEv', '_ZN10MtxTexture4BindEv', '_ZN10MtxTexture13CreateTextureEv',
    '_ZN10MtxTexture3GenEv', '_ZN7_JNIEnv19CallStaticIntMethodEP7_jclassP10_jmethodIDz',
    '_ZN7_JNIEnv22CallStaticObjectMethodEP7_jclassP10_jmethodIDz')
JNI = {0x388: 'GetStaticMethodID', 0x410: 'CallStaticIntMethodV', 0x398: 'CallStaticObjectMethodV',
       0x538: 'NewStringUTF', 0x5d8: 'GetIntArrayElements', 0x618: 'ReleaseIntArrayElements'}
ACTIVITY, FONT_SIZE = 0xAC71, 0x800
BIG_HEAP = 0x400_0000
MID = {'getFontHeight': 0x3E1, 'drawFont': 0x3E2}

if HAVE_DEPS:
    from unicorn.arm64_const import UC_ARM64_REG_X3  # noqa: E402
    import gl_oracle as GO  # noqa: E402

    from arm_harness import HEAP, HEAP_SIZE, STUB_BASE  # noqa: E402
    from arm_harness import RET_SENTINEL as _SENT  # noqa: E402
    from unicorn.arm64_const import UC_ARM64_REG_PC as _PC  # noqa: E402

    class TextOracle(GO.GLOracle):
        def __init__(self, so_path=DEFAULT_SO):
            super().__init__(so_path)
            self.native = tuple(self.native) + NATIVE
            self.use_block_hook()
            self.uc.mem_map(HEAP + HEAP_SIZE, BIG_HEAP - HEAP_SIZE)
            self.heap_size = BIG_HEAP
            base = STUB_BASE + 0x90000
            self.jni_addr = {}
            for k, (off, name) in enumerate(sorted(JNI.items())):
                a = base + 8 * k
                self.stub_names[a] = name
                self.jni_addr[off] = a
            self.uc.mem_write(base, bytes.fromhex('000080d2c0035fd6') * len(JNI))

            from unicorn import UC_HOOK_CODE
            self.draw_calls = 0
            self.draw_limit = None
            a = self.syms[SYM['draw5']]
            self.uc.hook_add(UC_HOOK_CODE, self._count_draw, begin=a, end=a)

        def _count_draw(self, uc, addr, size, _):
            """A ``DrawStringR`` whose word never fits calls ``DrawString`` forever: stop it."""
            self.draw_calls += 1
            if self.draw_limit is not None and self.draw_calls > self.draw_limit:
                uc.emu_stop()

        def clear_heap(self):
            """Zero only what the last case used."""
            used = self._brk - HEAP
            if used > 0:
                self.uc.mem_write(HEAP, bytes(used))
            self._brk = HEAP
            self.calls = []
else:                                                   # pragma: no cover
    TextOracle = None


# ================================================================== synthetic Java ===
# ================================================================== harness side ===
def _cstr(o, a, n=4096):
    return o.read(a, n).split(b'\0', 1)[0]


def _stubs(o, java: SynthFont):
    """libc, operator new, JNI and the GL extras on top of gl_oracle's recorders."""
    GO._gl_stubs(o)
    R, log = o.retval, o.gl
    o.java = []
    o.jstr, o.jarr = {}, {}

    def new(a):
        n = a[0] & 0xffffffffffff
        return o.alloc(max(16, n + 16))
    for s in ('_Znam', '_Znwm', '_Z7_MALLOCi', 'malloc'):
        R[s] = new
    for s in ('_ZdaPv', '_ZdlPv', '_Z5_FREEPv', 'free'):
        R[s] = lambda a: 0

    def memset(a):
        n = a[2] & 0xffffffff
        o.write(a[0], bytes([a[1] & 0xff]) * n)
        return a[0]

    def memcpy(a):
        if a[2] >> 47:                                  # a negative length: a crash on the device
            raise _Hang()
        n = a[2] & 0xffffffffffff
        o.write(a[0], o.read(a[1], n))
        return a[0]
    def memcpy_chk(a):                                  # (dst, src, n, dst_len)
        if a[2] > a[3]:
            raise _Hang()                               # __memcpy_chk aborts
        return memcpy(a)
    R['memset'] = memset
    R['memcpy'] = memcpy
    R['__memcpy_chk'] = memcpy_chk
    R['strlen'] = lambda a: len(_cstr(o, a[0]))
    R['__stack_chk_fail'] = lambda a: 0

    def strdup(a):
        return _put_str(o, _cstr(o, a[0]))
    R['_Z7_STRDUPPKc'] = strdup
    R['_Z11_STRDUP_TMPPKc'] = strdup
    R['_Z12_MALLOC_CTRLi'] = new

    def strcpy(a):
        o.write(a[0], _cstr(o, a[1]) + b'\0')
        return a[0]
    R['strcpy'] = strcpy

    def strcat_chk(a):
        d, t = _cstr(o, a[0]), _cstr(o, a[1])
        if len(d) + len(t) + 1 > (a[2] & 0xffffffffffff):
            raise _Hang()                               # __strcat_chk aborts
        o.write(a[0] + len(d), t + b'\0')
        return a[0]
    R['__strcat_chk'] = strcat_chk

    def vsprintf_chk(a):                                # (s, flag, slen, fmt, va_list *)
        out = _vsprintf(o, _cstr(o, a[3]), _va(o, a[4]))
        if len(out) + 1 > (a[2] & 0xffffffffffff):
            raise _Hang()                               # __vsprintf_chk aborts
        o.write(a[0], out + b'\0')
        o.printed.append(out.hex())
        return len(out)
    R['__vsprintf_chk'] = vsprintf_chk
    o.printed = []

    def gen(a):
        o.w32(a[1], TEX_NAME)
        log.append(['glGenTextures', a[0] & 0xffffffff])
        return 0
    R['glGenTextures'] = gen

    def teximage(a):
        w, h = o.s32(a[3]), o.s32(a[4])
        ptr = o.r64(o.sp())                            # the 9th argument
        data = o.read(ptr, max(0, w * h)) if ptr else None
        log.append(['glTexImage2D', a[0] & 0xffffffff, o.s32(a[1]), a[2] & 0xffffffff, w, h, o.s32(a[5]),
                    a[6] & 0xffffffff, a[7] & 0xffffffff, F._atlas_id(bytearray(data)) if data is not None else None])
        return 0
    R['glTexImage2D'] = teximage
    R['glTexParameteri'] = lambda a: log.append(['glTexParameteri', a[0] & 0xffffffff, a[1] & 0xffffffff,
                                                 o.s32(a[2])]) or 0
    R['glScissor'] = lambda a: log.append(['glScissor'] + [o.s32(a[k]) for k in range(4)]) or 0
    R['glTranslatef'] = lambda a: log.append(['glTranslatef', ''.join(GO._hx(o.sbits(k)) for k in range(3))]) or 0

    # ------------------------------------------------------------------- JNI ---
    def method_id(a):
        name = _cstr(o, a[2]).decode('latin-1')
        o.java.append(['GetStaticMethodID', name, _cstr(o, a[3]).decode('latin-1')])
        return MID.get(name, 0x3EF)

    def new_string(a):
        s = _cstr(o, a[1], 16)
        h = 0x5000 + len(o.jstr)
        o.jstr[h] = s
        return h

    def call_int(a):                                    # CallStaticIntMethodV(env, cls, mid, va)
        va = _va(o, a[3])
        px = va.double()
        if a[2] != MID['getFontHeight']:
            raise RuntimeError('unexpected int method')
        o.java.append(['getFontHeight', struct.pack('<f', f32(px)).hex()])
        return java.font_height(f32(px)) & 0xffffffff

    def call_obj(a):                                    # CallStaticObjectMethodV(env, cls, mid, va)
        va = _va(o, a[3])
        js, cell, flag = va.ptr(), o.s32(va.int()), o.s32(va.int())
        view = va.double()
        text = o.jstr[js]
        o.java.append(['drawFont', text.hex(), cell, struct.pack('<f', f32(view)).hex(), flag])
        vals = java.draw_font(text, cell, f32(view), flag)
        p = o.alloc(4 * len(vals) + 16)
        o.write(p, struct.pack(f'<{len(vals)}I', *[v & 0xffffffff for v in vals]))
        h = 0x6000 + len(o.jarr)
        o.jarr[h] = p
        return h
    R['GetStaticMethodID'] = method_id
    R['NewStringUTF'] = new_string
    R['CallStaticIntMethodV'] = call_int
    R['CallStaticObjectMethodV'] = call_obj
    R['GetIntArrayElements'] = lambda a: o.jarr[a[1]]
    R['ReleaseIntArrayElements'] = lambda a: 0
    env = o.alloc(16)
    table = o.alloc(0x800)
    o.w64(env, table)
    for off, addr in o.jni_addr.items():
        o.w64(table + off, addr)
    o.w64(o.syms['g_JNIEnv'], env)
    o.w64(o.syms['g_JNIActivity'], ACTIVITY)


_CSPEC = re.compile(rb'%([-+ #0]*)(\*|\d+)?(?:\.(\*|\d+))?(hh|h|ll|l|z|j|t)?([diuxXoscp%])')


def _vsprintf(o, fmt: bytes, va) -> bytes:
    """libc's formatting, through Python's ``%`` (the same rules for these conversions)."""
    out, pos = bytearray(), 0
    for m in _CSPEC.finditer(fmt):
        out += fmt[pos:m.start()]
        pos = m.end()
        fl, w, p, ln, cv = m.groups()
        if cv == b'%':
            out += b'%'
            continue
        if w == b'*':
            w = str(o.s32(va.int())).encode()
        if p == b'*':
            p = str(o.s32(va.int())).encode()
        spec = b'%' + fl + (w or b'') + (b'.' + p if p is not None else b'')
        wide = ln in (b'l', b'll', b'z', b'j', b't')
        if cv in (b'd', b'i'):
            v = va.ptr() if wide else va.int()
            bits = 64 if wide else 32
            v = v - (1 << bits) if v >> (bits - 1) else v
            out += (spec + b'd') % v
        elif cv in (b'u', b'x', b'X', b'o'):
            v = va.ptr() if wide else va.int()
            out += (spec + (b'd' if cv == b'u' else cv)) % v
        elif cv == b's':
            out += (spec + b's') % _cstr(o, va.ptr())
        elif cv == b'c':
            out += (spec + b's') % bytes([va.int() & 0xff])
        else:
            out += (spec + b'x') % va.ptr()
    out += fmt[pos:]
    return bytes(out)


class _va:
    """An AArch64 ``va_list`` (stack, gr_top, vr_top, gr_offs, vr_offs)."""

    def __init__(self, o, p):
        self.o = o
        self.stack, self.gr_top, self.vr_top = o.r64(p), o.r64(p + 8), o.r64(p + 16)
        self.gr, self.vr = o.r32(p + 24, True), o.r32(p + 28, True)

    def _g(self):
        if self.gr < 0:
            v = self.o.r64(self.gr_top + self.gr)
            self.gr += 8
            return v
        v = self.o.r64(self.stack)
        self.stack += 8
        return v

    def int(self):
        return self._g() & 0xffffffff

    def ptr(self):
        return self._g()

    def double(self):
        if self.vr < 0:
            b = self.o.read(self.vr_top + self.vr, 8)
            self.vr += 16
        else:
            b = self.o.read(self.stack, 8)
            self.stack += 8
        return struct.unpack('<d', b)[0]


# ---------------------------------------------------------------- the font object ---
def font_state(o, p):
    """The ``MtxFont`` at *p* in the model's ``state()`` shape."""
    def f(off):
        return struct.unpack('<f', o.read(p + off, 4))[0]
    nodes_p = o.r64(p + 0xb0)
    idx = {}
    nodes = []
    for k in range(F.N_GLYPHS if nodes_p else 0):
        a = nodes_p + 0x28 * k
        idx[a] = k
        nodes.append([o.r32(a, True), o.r32(a + 4, True), o.r32(a + 8, True), o.r32(a + 12, True), o.r8(a + 0x14)])

    def chain(start, link):
        out, a = [], start
        while a and len(out) <= F.N_GLYPHS:
            out.append(o.r32(a + 0x10, True))
            a = o.r64(a + link)
        return out
    qn = o.r32(p + 0x790, True)
    atlas_p, tw, th = o.r64(p + 0xa8), o.r32(p + 0x18, True), o.r32(p + 0x1c, True)
    return {'f': [G._arr([f(0), f(4)]), o.r32(p + 8, True), G._arr([f(0xc), f(0x10)]),
                  o.r32(p + 0x14, True), tw, th, G._arr([f(0x20)]), o.r32(p + 0x24, True),
                  o.r32(p + 0xa0, True), o.r32(p + 0xd8, True), G._arr([f(0xe8)]), o.r8(p + 0xec),
                  o.r8(p + 0x794)],
            'hcache': [[o.r8(p + 0xf0 + 12 * k), o.read(p + 0xf4 + 12 * k, 8).hex()] for k in range(8)],
            'queue': [[o.r32(p + 0x150 + 4 * k, True), o.r32(p + 0x470 + 4 * k, True)] for k in range(max(0, qn))],
            'lru': chain(o.r64(p + 0xb8), 0x20), 'free': chain(o.r64(p + 0xc8), 0x20),
            'nodes': nodes,
            'atlas': F._atlas_id(bytearray(o.read(atlas_p, tw * th))) if atlas_p else None}


# ================================================================== the font family ===
STR_POOL = [b'A', b'Hello', b'HP 999/999', b'Gil', b'a b  c', b'well-known word', b'\n', b'one\ntwo',
            'あいう'.encode(), 'ファイア'.encode(), 'été'.encode(),
            '« Bonjour ! »'.encode(), 'x\U0001F600y'.encode(), b'\x07bell', b'tab\there',
            '　　'.encode(), b'  lead', b'trail  ', b'']


def rand_text(r, n=None, long=False, invalid=False):
    """A random UTF-8 string: pool pieces, ASCII, kana, accents, newlines, spaces, hyphens; with
    *invalid* also bytes no encoder writes (0xFE / 0xFF, lone continuations, 0xC1).  Outside the
    ``utf8`` family strings stay valid: a lead byte that claims more bytes than are left makes
    the routines read past the terminator, and ``DrawStringR`` dereferences NULL on a newline
    followed by 0xFE / 0xFF — undefined in the game."""
    out = bytearray()
    for _ in range(n if n is not None else r.choice((1, 2, 3, 5, 8))):
        k = r.random()
        if k < 0.3:
            out += r.choice(STR_POOL)
        elif k < 0.5:
            out += bytes(r.choice(b'abcdefghijklmnopqrstuvwxyzABCDEFGHIJ0123456789 -.,!?:;') for _ in range(r.randint(1, 9)))
        elif k < 0.65:
            out += ''.join(chr(r.randint(0x3041, 0x3093)) for _ in range(r.randint(1, 6))).encode()
        elif k < 0.75:
            out += r.choice((b' ', b'  ', b'\n', b'-', b' - ', b'\n\n'))
        elif k < 0.85:
            out += ''.join(chr(r.randint(0xa0, 0x24f)) for _ in range(r.randint(1, 4))).encode()
        elif k < 0.9 and long:
            out += ''.join(chr(r.randint(0x4e00, 0x4fff)) for _ in range(r.randint(20, 80))).encode()
        elif k < 0.93 and invalid:
            out += bytes([r.choice((0x80, 0xbf, 0xc1, 0xfe, 0xff))])
        else:
            out += ''.join(chr(r.randint(0x1F300, 0x1F64F)) for _ in range(r.randint(1, 2))).encode()
    return bytes(out).replace(b'\0', b'')


def _colour(r):
    return r.choice((0xffffffff, 0x000000ff, 0xff8000c0, r.getrandbits(32)))


def gen_font(r):
    size = r.choice((16, 16, 20, 12, 24, r.randint(4, 40)))
    st = {'java': {'seed': r.getrandbits(32), 'k': r.choice((1.0, 1.2, 1.25, 1.5, 0.9, r.uniform(0.6, 1.8))),
                   'c': r.choice((0.0, 1.0, 2.0, r.uniform(-2, 4))), 'short': r.choice((0.0, 0.0, 0.2))},
          'scale': r.choice((1.0, 1.0, 1.5, 2.0, 1.875, 0.75, r.uniform(0.5, 3.0))),
          'shadow': r.choice((0, 0, 1))}
    ops = [['create', size]]
    many = r.random() < 0.15                           # past the 200 glyphs
    for _ in range(r.choice((2, 4, 8, 14))):
        k = r.random()
        t = rand_text(r, long=many)
        if k < 0.12:
            ops.append(['setsize', r.choice((size, 16, 20, 12, r.randint(4, 40)))])
        elif k < 0.22:
            ops.append(['sync', r.choice((0, 1, 1))])
        elif k < 0.32:
            ops.append(['width', t.hex()])
        elif k < 0.52:
            ops.append(['draw', t.hex(), r.randint(-50, 700), r.randint(-50, 400), _colour(r), r.choice((0, 1, 1))])
        elif k < 0.57:
            ops.append(['draw4', t.hex(), r.randint(-50, 700), r.randint(-50, 400), _colour(r)])
        elif k < 0.72:
            ops.append(['drawr', t.hex(), r.randint(-50, 700), r.randint(-50, 400), _colour(r), r.choice((0, 1)),
                        r.choice((0, -1, 40, 100, 200, 480, r.randint(1, 600))), r.choice((0, 1)), r.choice((0, 1))])
        elif k < 0.77:
            ops.append(['sizer', t.hex(), r.choice((0, -1, 100, 300, r.randint(1, 600))), r.choice((0, 1)),
                        r.choice((0, 1))])
        elif k < 0.82:
            ops.append(['lang', r.choice((0, 1, 2, 3, 5, 6, 8, 9, -1))])
        elif k < 0.87:
            ops.append(['glyph', F.utf8_char(t + b'\0', 0) if t else 0x41])
        elif k < 0.9:
            ops.append(['check', t.hex(), r.choice((len(t), 0, 1, 3)), r.choice((0, 1))])
        elif k < 0.93:
            ops.append(['mkglyph', F.utf8_char(t + b'\0', 0) if t else 0x41, r.choice((size, 16, 20))])
        elif k < 0.96:
            ops.append(['shadow', r.choice((0, 1))])
        else:
            ops.append(['cwidth', F.utf8_char(t + b'\0', 0) if t else 0x41])
    return {'case': 'font', 'state': st, 'args': {'ops': ops}}


def _safe(t: bytes) -> bool:
    """No lead byte 0xF8..0xFB (undefined in GetUTF8Char)."""
    return not any(0xf8 <= b <= 0xfb for b in t)


def _put_str(o, t: bytes):
    p = o.alloc(len(t) + 16)
    o.write(p, t + b'\0')
    return p


def _drawr_out(o, p_lines, p_out, nmax=1024):
    n = o.r32(p_lines, True) if p_lines else None
    out = None
    if p_out:
        out = []
        for k in range(min(nmax, n if n is not None else nmax)):
            q = o.r64(p_out + 8 * k)
            if not q:
                break
            out.append(_cstr(o, q).hex())
    return n, out


def arm_font(o, case, max_ins=40_000_000):
    st, ops = case['state'], case['args']['ops']
    java = SynthFont(**st['java'])
    o.clear_heap()
    o.null_hits.clear()
    o.retval = {}
    _stubs(o, java)
    fp = o.alloc(FONT_SIZE)
    o.call(o.syms[SYM['init']], fp)
    o.write(fp + 0xe8, struct.pack('<f', f32(st['scale'])))
    o.w8(fp + 0xec, st['shadow'])
    o.gl.clear()
    o.java.clear()
    ret = []
    cell_of = {}
    for op in ops:
        k = op[0]
        if k == 'create':
            o.call(o.syms[SYM['create']], fp, op[1], max_ins=max_ins)
            base = o.r64(fp + 0xb0)
            cell_of = {base + 0x28 * j: j for j in range(F.N_GLYPHS)} if base else {}
            ret.append(None)
        elif k == 'setsize':
            o.call(o.syms[SYM['setsize']], fp, op[1], 0, max_ins=max_ins)
            ret.append(None)
        elif k in ('glyph', 'mkglyph'):
            args = (op[1],) if k == 'glyph' else (op[1], op[2])
            g = o.call(o.syms[SYM[k]], fp, *args, max_ins=max_ins)
            ret.append(cell_of.get(g, -1) if g else -1)
        elif k == 'cwidth':
            ret.append(o.s32(o.call(o.syms[SYM['cwidth']], fp, op[1], max_ins=max_ins)))
        elif k == 'sync':
            o.call(o.syms[SYM['sync']], fp, op[1], max_ins=max_ins)
            ret.append(None)
        elif k == 'lang':
            o.call(o.syms[SYM['lang']], fp, op[1])
            ret.append(None)
        elif k == 'shadow':
            o.w8(fp + 0xec, op[1])
            ret.append(None)
        elif k == 'check':
            p = _put_str(o, bytes.fromhex(op[1]))
            ret.append(o.s32(o.call(o.syms[SYM['check']], fp, p, op[2], op[3], max_ins=max_ins)))
        elif k == 'width':
            p = _put_str(o, bytes.fromhex(op[1]))
            ret.append(o.s32(o.call(o.syms[SYM['width']], fp, p, max_ins=max_ins)))
        elif k == 'draw':
            p = _put_str(o, bytes.fromhex(op[1]))
            ret.append(o.s32(o.call(o.syms[SYM['draw5']], fp, p, op[2], op[3], op[4], op[5], max_ins=max_ins)))
        elif k == 'draw4':
            p = _put_str(o, bytes.fromhex(op[1]))
            ret.append(o.s32(o.call(o.syms[SYM['draw4']], fp, p, op[2], op[3], op[4], max_ins=max_ins)))
        elif k in ('drawr', 'sizer', 'drawr5'):
            p = _put_str(o, bytes.fromhex(op[1]))
            wh = o.alloc(16)
            if k == 'drawr5':
                o.call(o.syms[SYM['drawr5']], fp, p, op[2], op[3], op[4], op[5], max_ins=max_ins)
                ret.append(None)
                continue
            lines = wh + 8 if op[-2] else 0
            out = o.alloc(8 * 1024) if op[-1] else 0
            o.draw_calls, o.draw_limit = 0, 400              # a legit DrawStringR calls it < 130 times here
            try:
                if k == 'drawr':
                    # (this, s, x, y, colour, draw, &w, &h) in x0..x7; max_w, &lines, out on the stack
                    o.uc.reg_write(UC_ARM64_REG_X3, 0)
                    _call_stack(o, SYM['drawr'], [fp, p, op[2], op[3], op[4], op[5], wh, wh + 4],
                                [op[6], lines, out], max_ins)
                else:
                    _call_stack(o, SYM['sizer'], [fp, p, wh, wh + 4, op[2], lines, out], [], max_ins)
            except _Hang:
                ret.append('hang')
                break
            finally:
                o.draw_limit = None
            n, strs = _drawr_out(o, lines, out)
            ret.append([o.r32(wh, True), o.r32(wh + 4, True), n, strs])
    if 'hang' in ret:                                   # nothing after a hang is meaningful
        return {'ret': ret}
    return {'ret': ret, 'gl': o.gl, 'java': o.java, 'font': font_state(o, fp), 'null': len(o.null_hits)}


class _Hang(Exception):
    pass


def _call_stack(o, sym, regs, stack_args, max_ins):
    """A call with arguments past x7 on the stack (8 bytes each)."""
    from unicorn.arm64_const import UC_ARM64_REG_PC, UC_ARM64_REG_SP
    from arm_harness import RET_SENTINEL, STACK, STACK_SZ
    addr = o.syms[sym]
    o.target = addr
    o.calls = []
    sp = STACK + STACK_SZ - 0x1000
    for k, v in enumerate(stack_args):
        o.w64(sp + 8 * k, v)
    uc = o.uc
    uc.reg_write(UC_ARM64_REG_SP, sp)
    from arm_harness import ARG_REGS
    for rg, v in zip(ARG_REGS, regs):
        uc.reg_write(rg, v & 0xFFFFFFFFFFFFFFFF)
    from unicorn.arm64_const import UC_ARM64_REG_X30, UC_ARM64_REG_TPIDR_EL0
    uc.reg_write(UC_ARM64_REG_X30, RET_SENTINEL)
    uc.reg_write(UC_ARM64_REG_TPIDR_EL0, STACK)
    uc.emu_start(addr, RET_SENTINEL, count=max_ins)
    if uc.reg_read(UC_ARM64_REG_PC) != RET_SENTINEL:
        raise _Hang()


# ================================================================== the utf8 family ===
def gen_utf8(r):
    """Random strings, invalid bytes too (0xFE / 0xFF, lone continuations, 0xC1, 5- and 6-byte
    leads — but no 0xF8..0xFB lead under ``GetUTF8Char``, which is undefined there), and calls
    at random offsets."""
    ops = []
    for _ in range(r.choice((1, 3, 6, 10))):
        t = rand_text(r, invalid=True)
        if r.random() < 0.2:
            t += bytes([r.choice((0xf8, 0xfb, 0xfc, 0xfd, 0xe3, 0xf0))])
        k = r.choice(('size', 'char', 'ptr', 'ptr', 'charat', 'len', 'len', 'wordend', 'wordend', 'wordend'))
        i = r.choice((0, 0, 0, 1, 2, len(t), r.randint(0, max(0, len(t)))))
        if k in ('char', 'charat', 'wordend') and not _safe(t):
            t = bytes(b for b in t if not 0xf8 <= b <= 0xfb)
            i = min(i, len(t))
        if k in ('ptr', 'charat'):
            ops.append([k, t.hex(), i, r.choice((0, 1, 2, 3, 5, 9))])
        elif k == 'wordend':
            ops.append([k, t.hex(), i, r.choice((0, 1, 2, 3, 5, 6, 7, 8, 9, -1, 2, 2))])
        else:
            ops.append([k, t.hex(), i])
    if r.random() < 0.05:
        ops.append([r.choice(('size', 'char', 'len', 'ptr', 'wordend')), None, 0] +
                   ([1] if r.random() < 0.5 else [2]))
    return {'case': 'utf8', 'state': {}, 'args': {'ops': [op[:3] if op[0] in ('size', 'char', 'len') else op for op in ops]}}


def arm_utf8(o, case, max_ins=2_000_000):
    o.clear_heap()
    o.null_hits.clear()
    o.retval = {}
    _stubs(o, SynthFont(0))
    out = []
    for op in case['args']['ops']:
        k, t, i = op[0], op[1], op[2]
        p = _put_str(o, bytes.fromhex(t)) + i if t is not None else 0
        sym = {'size': 'u8size', 'char': 'u8char', 'ptr': 'ptr', 'charat': 'charat', 'len': 'len',
               'wordend': 'wordend'}[k]
        args = (p,) if len(op) == 3 else (p, op[3])
        v = o.call(o.syms[SYM[sym]], *args, max_ins=max_ins)
        if k in ('ptr', 'wordend'):
            out.append(None if v == 0 else v - (p - i))
        else:
            out.append(o.s32(v))
    return {'ret': out, 'null': len(o.null_hits)}


# ============================================================ the gfx / game families ===
GC_SIZE, GC_GFX, GC_COLOUR, GC_LANG, GC_BLINK, GC_SYSMES = 0x7c240, 0x172f8, 0x10, 0xc, 0x17540, 0x4de00
G_FONT, G_VIEWPORT = 0x4b0, 0x4c8
WRAP_OPS = frozenset(('gdrawr', 'gwidthr', 'gheightr', 'multi', 'multi5', 'lines', 'parse'))
FONT_OPS = ('sync', 'setsize', 'lang', 'shadow')


def _text_gfx(r):
    """A graphics object: the 2D mode most of the time (as the game draws text), else the
    gl family's matrices; a viewport of a real screen or an odd one."""
    st = GO._state(r, 0) if HAVE_DEPS else {}
    st.pop('tex', None)
    if r.random() < 0.7:
        g = G.Graphics3D(None)
        w, h = r.choice(((640.0, 384.0), (640.0, 384.0), (640.0, 480.0), (853.0, 384.0)))
        g.set_2d_mode_matrix(f32(w), f32(h))
        st['m0'], st['m1'] = G._arrhex(g.m[0]), G._arrhex(g.m[1])
        if r.random() < 0.3:
            st['m0'] = G._arrhex(G.mat_translate(f32(r.uniform(-64, 64)), f32(r.uniform(-64, 64)), 0.0))
        st['mode'] = 0
    st['viewport'] = list(r.choice(((640.0, 384.0), (1280.0, 768.0), (1920.0, 1080.0), (960.0, 540.0),
                                    (800.0, 480.0), (2560.0, 1440.0), (f32(r.uniform(100, 3000)), f32(r.uniform(100, 2000))),
                                    (641.5, 383.25), (0.0, 0.0))))
    return st


def _text_state(r, font=True):
    size = r.choice((16, 16, 20, 20, 12, 24, r.randint(4, 40)))
    vw = None
    st = {'java': {'seed': r.getrandbits(32), 'k': r.choice((1.0, 1.2, 1.25, 1.5, r.uniform(0.6, 1.8))),
                   'c': r.choice((0.0, 1.0, 2.0, r.uniform(-2, 4))), 'short': r.choice((0.0, 0.0, 0.2))},
          'gfx': _text_gfx(r),
          'font': {'size': size, 'scale': r.choice((1.0, 1.0, 1.5, 2.0, 1.875, 3.0, 0.75, r.uniform(0.5, 3.0))),
                   'shadow': r.choice((0, 0, 1)), 'lang': r.choice((0, 0, 1, 2, 8))} if font else None,
          'gc': {'colour': _colour(r), 'lang': r.choice((0, 1, 2, 3, 6, 9, -1)), 'blink': r.getrandbits(8)}}
    sm = _sysmes(r)
    sm[4] = r.choice((b':', b':', b'\xef\xbc\x9a', b' ', b''))
    st['gc']['sysmes'] = {f'{k}': v.hex() for k, v in sm.items()}
    st['gc']['colon'] = sm[4].hex()
    del vw
    return st


def _font_op(r):
    k = r.choice(FONT_OPS + ('sync', 'sync'))
    if k == 'sync':
        return ['sync', r.choice((1, 1, 1, 0))]
    if k == 'setsize':
        return ['setsize', r.choice((16, 20, 12, 24, r.randint(4, 40)))]
    if k == 'lang':
        return ['lang', r.choice((0, 1, 2, 3, 8, 9))]
    return ['shadow', r.choice((0, 1))]


def _flags(r):
    return r.choice((0, 0, 2, 4, 6, 0x10, 0x20, 0x30, 0x12, 0x14, 0x22, 9, 8, 0x60, 1, r.getrandbits(8), -1))


def _xy(r):
    return r.choice((0, 320, 192, r.randint(-100, 700), r.randint(-100, 450), -2 ** 31, 2 ** 31 - 1))


def _maxw(r):
    return r.choice((0, -1, 100, 200, 300, 480, 600, r.randint(1, 700)))


def gen_gfx(r):
    st = _text_state(r, font=r.random() > 0.08)
    ops = [['sync', 1]] if st['font'] and r.random() < 0.7 else []
    for _ in range(r.choice((1, 2, 4, 6, 10))):
        t = rand_text(r).hex()
        k = r.random()
        if not st['font']:
            ops.append(['gdraw', t, _xy(r), _xy(r), _flags(r)] if k < 0.6 else
                       ['gdrawr', t, _xy(r), _xy(r), _flags(r), _maxw(r)])
            continue
        if k < 0.3:
            ops.append(['gdraw', t, _xy(r), _xy(r), _flags(r)])
        elif k < 0.45:
            ops.append(['gdrawr', t, _xy(r), _xy(r), _flags(r), _maxw(r)])
        elif k < 0.52:
            ops.append(['gwidth', t])
        elif k < 0.57:
            ops.append(['gwidthr', t, _maxw(r)])
        elif k < 0.62:
            ops.append(['gheightr', t, _maxw(r)])
        elif k < 0.65:
            ops.append([r.choice(('gfsize', 'gvsize'))])
        elif k < 0.75:
            ops.append(['gnum', r.choice((0, 7, 42, 999, -5, 9999999, -2 ** 31, r.randint(-10 ** 6, 10 ** 6))),
                        _xy(r), _xy(r), _flags(r), r.choice((0, 1, 2, 3, 4, 8, -1, 20)), r.choice((0, 1, 2))])
        elif k < 0.8:
            ops.append(['colour', _colour(r)])
        else:
            ops.append(_font_op(r))
    return {'case': 'gfx', 'state': st, 'args': {'ops': _frames(r, ops, st['font'])}}


def _frames(r, ops, font=True):
    """The same text drawn over two or three frames with ``Sync(true)`` between, as the
    game does: a string's glyphs are created in the first and drawn from the second."""
    if not font or r.random() < 0.15:
        return ops
    out = list(ops)
    for _ in range(r.choice((1, 1, 2))):
        out += [['sync', 1]] + [list(op) for op in ops]
    return out


def gen_game(r):
    st = _text_state(r)
    ops = [['sync', 1]] if r.random() < 0.7 else []
    for _ in range(r.choice((1, 2, 4, 6, 10))):
        t = rand_text(r).hex()
        k = r.random()
        if k < 0.15:
            ops.append([r.choice(('cdraw', 'cdraw4')), t, _xy(r), _xy(r), _flags(r)])
        elif k < 0.22:
            ops.append(['low', t, _xy(r), _xy(r)])
        elif k < 0.27:
            ops.append([r.choice(('sw', 'gsw')), t])
        elif k < 0.37:
            ops.append([r.choice(('multi', 'multi5')), t, _xy(r), _xy(r), _flags(r), _maxw(r)])
        elif k < 0.43:
            ops.append(['value', r.choice((0, 1, 255, 9999, -1, -2 ** 31, r.randint(-10 ** 7, 10 ** 7))),
                        _xy(r), _xy(r), _flags(r)])
        elif k < 0.5:
            ops.append(['frame', t, _xy(r), _xy(r), _flags(r), _colour(r), _colour(r)])
        elif k < 0.58:
            ops.append(['time', r.choice((0, 59, 60, 3599, 3600, 359999, 360000, -1, -61, 2 ** 31 - 1,
                                          r.randint(0, 400000))), _xy(r), _xy(r), r.choice((0, 1, 2))])
        elif k < 0.6:
            ops.append(['blink', r.getrandbits(8)])
        elif k < 0.65:
            ops.append([r.choice(('setcolor', 'setcolor2', 'setcolor1')), _colour(r)])
        elif k < 0.68:
            ops.append(['getcolor'] + [r.choice((0, 255, 128, -1, 256, r.randint(-300, 300))) for _ in range(4)])
        elif k < 0.7:
            ops.append(['syscolor', r.getrandbits(32) - (1 << 31)])
        elif k < 0.72:
            ops.append(['small', r.choice((0, 1, 2, 3, 6, 8, 9, -1, 33))])
        elif k < 0.75:
            ops.append(['numstr', r.choice((0, 5, 42, 100, 99999, -7, -2 ** 31, r.randint(0, 10 ** 9))),
                        r.choice((0, 1, 2, 3, 4, 8, 9, 10, 12, -1)), r.choice((0, 1, 2, 3))])
        elif k < 0.78:
            ops.append([r.choice(('lines', 'parse')), t, _maxw(r)])
        else:
            ops.append(_font_op(r))
    return {'case': 'game', 'state': st, 'args': {'ops': _frames(r, ops)}}


def _arm_text_env(o, case):
    st = case['state']
    java = SynthFont(**st['java'])
    o.clear_heap()
    o.null_hits.clear()
    o.retval = {}
    _stubs(o, java)
    gs = st['gfx']
    g = GO.install_gfx(o, gs)
    o.write(g + G_VIEWPORT, struct.pack('<2f', *gs['viewport']))
    fp = 0
    if st['font']:
        fs = st['font']
        fp = o.alloc(FONT_SIZE)
        o.call(o.syms[SYM['init']], fp)
        o.write(fp + 0xe8, struct.pack('<f', f32(fs['scale'])))
        o.w8(fp + 0xec, fs['shadow'])
        o.call(o.syms[SYM['create']], fp, fs['size'], max_ins=40_000_000)
        o.call(o.syms[SYM['lang']], fp, fs['lang'])
    o.w64(g + G_FONT, fp)
    c = st['gc']
    gc = o.alloc(GC_SIZE)
    o.w32(gc + GC_COLOUR, c['colour'])
    o.w32(gc + GC_LANG, c['lang'])
    o.w64(gc + GC_GFX, g)
    o.w8(gc + GC_BLINK, c['blink'])
    sysmes = {int(k): bytes.fromhex(v) for k, v in c.get('sysmes', {}).items()}
    sysmes[4] = bytes.fromhex(c['colon'])
    tbl = o.alloc(8 * 0x100)
    empty = _put_str(o, b'')
    for k in range(0x100):
        o.w64(tbl + 8 * k, _put_str(o, sysmes[k]) if k in sysmes else empty)
    o.w64(gc + GC_SYSMES, tbl)
    app = o.alloc(16)
    o.w64(app, gc)
    o.w64(app + 8, fp)                                   # the App's font (SetMessage measures with it)
    o.w64(o.syms['g_myApplet'], app)
    return g, fp, gc


def arm_text(o, case, max_ins=40_000_000):
    g, fp, gc = _arm_text_env(o, case)
    ret = []

    def call(sym, *args):
        return o.call(o.syms[sym], *args, max_ins=max_ins)
    for op in case['args']['ops']:
        k, a = op[0], op[1:]
        if k in WRAP_OPS:
            o.draw_calls, o.draw_limit = 0, 2000
        n0 = len(ret)
        t = _put_str(o, bytes.fromhex(a[0])) if a and isinstance(a[0], str) else 0
        try:
            if k == 'sync':
                call(SYM['sync'], fp, a[0]); ret.append(None)
            elif k == 'setsize':
                call(SYM['setsize'], fp, a[0], 0); ret.append(None)
            elif k == 'lang':
                call(SYM['lang'], fp, a[0]); ret.append(None)
            elif k == 'shadow':
                o.w8(fp + 0xec, a[0]); ret.append(None)
            elif k == 'colour':
                o.w32(g + GO.F_COLOUR, a[0]); ret.append(None)
            elif k == 'blink':
                o.w8(gc + GC_BLINK, a[0]); ret.append(None)
            elif k == 'gdraw':
                ret.append(o.s32(call(GSYM[k], g, t, *a[1:])))
            elif k == 'gdrawr':
                call(GSYM[k], g, t, *a[1:]); ret.append(None)
            elif k in ('gwidth',):
                ret.append(o.s32(call(GSYM[k], g, t)))
            elif k in ('gwidthr', 'gheightr'):
                ret.append(o.s32(call(GSYM[k], g, t, a[1])))
            elif k in ('gfsize', 'gvsize'):
                ret.append(o.s32(call(GSYM[k], g)))
            elif k == 'gnum':
                call(GSYM[k], g, *a); ret.append(None)
            elif k in ('setcolor', 'setcolor1'):
                call(GSYM[k], gc, a[0]); ret.append(None)
            elif k == 'setcolor2':
                call(GSYM[k], gc, g, a[0]); ret.append(None)
            elif k == 'getcolor':
                ret.append(o.s32(call(GSYM[k], gc, *a)))
            elif k == 'syscolor':
                ret.append(o.s32(call(GSYM[k], gc, a[0])))
            elif k == 'small':
                o.w32(gc + GC_LANG, a[0])
                ret.append(o.s32(call(GSYM[k], gc)))
            elif k == 'cdraw':
                ret.append(o.s32(call(GSYM[k], gc, g, t, *a[1:])))
            elif k == 'cdraw4':
                ret.append(o.s32(call(GSYM[k], gc, t, *a[1:])))
            elif k == 'low':
                ret.append(o.s32(call(GSYM[k], gc, t, *a[1:])))
            elif k in ('sw', 'gsw'):
                ret.append(o.s32(call(GSYM[k], gc, t)))
            elif k == 'multi':
                call(GSYM[k], gc, g, t, *a[1:]); ret.append(None)
            elif k == 'multi5':
                call(GSYM[k], gc, t, *a[1:]); ret.append(None)
            elif k == 'value':
                ret.append(o.s32(call(GSYM[k], gc, *a)))
            elif k == 'frame':
                call(GSYM[k], gc, t, *a[1:]); ret.append(None)
            elif k == 'time':
                call(GSYM[k], gc, g, *a); ret.append(None)
            elif k == 'lines':
                ret.append(o.s32(call(GSYM[k], gc, fp, t, a[1])))
            elif k == 'numstr':
                ret.append(_cstr(o, call('_ZN9MenuClass15GetNumberStringEiib', gc + 0x34460, *a)).hex())
            elif k == 'parse':
                out = o.alloc(8 * 1024)
                call(GSYM[k], gc, fp, t, a[1], out)
                ret.append(_drawr_out(o, 0, out)[1])
            else:
                raise ValueError(k)
            if k in WRAP_OPS and o.uc.reg_read(_PC) != _SENT:
                raise _Hang()
        except _Hang:
            del ret[n0:]
            ret.append('hang')
            break
        finally:
            o.draw_limit = None
    if 'hang' in ret:
        return {'ret': ret}
    return {'ret': ret, 'gl': o.gl, 'java': o.java, 'gfx': GO.snapshot(o, g),
            'colour': [o.r32(g + GO.F_COLOUR), o.r32(gc + GC_COLOUR)],
            'font': font_state(o, fp) if fp else None, 'null': len(o.null_hits)}


# ================================================================ the field family ===
GC_SCENE, GC_MAPS, GC_CONST = 0x19fe0, 0x1a020, 0x44c90
G_RT, G_ORIGIN, G_RATIO, G_SCISSOR, G_SIDX, G_SRECT = 0x10, 0x4c0, 0x5b4, 0x4e0, 0x4e4, 0x4e8
FIELD_OPS = ('message', 'mtext', 'mname', 'micon', 'mwindow', 'select', 'starty', 'mapname', 'money',
             'timer', 'sentence')
DIGITS = {'ascii': [str(d).encode() for d in range(10)],
          'wide': [chr(0xff10 + d).encode() for d in range(10)]}


def _sysmes(r):
    d = DIGITS[r.choice(('ascii', 'wide', 'wide'))]
    out = {4: r.choice((b':', '：'.encode())), 5: r.choice((b':', '：'.encode(), b'TIME')),
           0xcb: r.choice((b'Gil', b'G', 'ギル'.encode()))}
    for k in range(10):
        out[0xe6 + k] = d[k]
    for k in r.sample(range(0x100), 6):
        out.setdefault(k, rand_text(r, 1))
    return out


def _field_gfx(r):
    st = _text_gfx(r)
    sc = r.choice((1.0, 1.0, 1.875, 2.8125, 3.0, 2.0))
    vw, vh = float(int(640 * sc)), float(int(384 * sc))
    st['viewport'] = [vw, vh]
    st['origin'] = list(r.choice(((0.0, 0.0), (0.0, 0.0), (60.0, 0.0), (0.0, 36.0))))
    st['ratio'] = [f32(640.0 / vw), f32(384.0 / vh)]
    st['depth'], st['stack'] = 0, []
    return st


def _short(r):
    return rand_text(r, r.choice((1, 1, 2, 3))).replace(b'\n', b' ')[:60]


def _message(r):
    """A message: words, newlines, now and then a run long enough to wrap twice."""
    parts = []
    for _ in range(r.choice((1, 2, 4, 6, 10))):
        k = r.random()
        if k < 0.5:
            parts.append(bytes(r.choice(b'abcdefghijklmnopqrstuvwxyz') for _ in range(r.randint(1, 9))))
        elif k < 0.7:
            parts.append(''.join(chr(r.randint(0x3041, 0x3093)) for _ in range(r.randint(1, 12))).encode())
        elif k < 0.8:
            parts.append(b'\n')
        elif k < 0.9:
            parts.append(r.choice((b'-', b'!', b'?', b'...', b'HP', b'Gil')))
        else:
            parts.append(r.choice(STR_POOL[:12]))
    return b' '.join(parts).replace(b'\0', b'')


def gen_field(r):
    st = _text_state(r)
    st['gfx'] = _field_gfx(r)
    if r.random() < 0.8:                               # the App's screen ratio, as the game sets it
        st['font']['scale'] = f32(st['gfx']['viewport'][0] / 640.0)
    const = bytearray(r.getrandbits(8) for _ in range(0x100))
    const[0x70] = r.choice((3, 3, 3, 2, 4, 0))
    const[0x6d] = r.choice((8, 10, 16, 0, r.randrange(256)))
    const[0x6b] = r.choice((8, 16, 4, 0))
    const[0x67] = r.choice((8, 4, 0))
    const[0x6e] = r.choice((0, 0, 1, 3))              # the paged style (retail 0)
    st['gc'].update({'const': bytes(const).hex(),
                     'money': r.choice((0, 50, 999999, 9999999, -5, r.randint(0, 10 ** 6))),
                     'maps': [b''.hex()] + [r.choice((_short(r), _short(r) + b'\n' + _short(r), b'')).hex()
                                            for _ in range(r.randint(1, 6))],
                     'scene': r.choice((0, 0, 0xe, 0xf, 3))})
    words = {}

    def put(off, kind, v):
        words[f'{off:#x}'] = [kind, v]
    nl = r.choice((0, 1, 2, 3, 4, 6, 9))
    lines = [_short(r) for _ in range(nl)]
    per = const[0x70]
    state = r.choice((0, 1, 1, 2, 3, 3))
    page = r.choice((0, 0, 1, 2))
    shown = r.randint(0, max(0, per))
    if state == 1:                                     # the typed line must exist
        if nl == 0:
            state = 3
        else:
            while min(page * per + shown, nl) >= nl:
                if shown > 0:
                    shown -= 1
                elif page > 0:
                    page -= 1
                else:
                    break
            if min(page * per + shown, nl) >= nl:
                state = 3
    end = min(page * per + shown, nl)
    typed = r.choice((0, 1, 3, 7, 30)) if state == 1 else 0
    if state == 1:
        typed = min(typed, len(lines[end]) + 2)
    put(0x340, 'i', state)
    put(0x34c, 'b', r.choice((0, 8, 0xff, 3)))
    put(0x350, 'i', r.choice((0, 0, 2, 4, 6, 0x20, 0x40, 0x60, 0x22, 0x44, r.getrandbits(8))))
    put(0x354, 'i', page)
    put(0x358, 'i', shown)
    put(0x35c, 'i', typed)
    put(0x360, 'i', r.choice((0, 1, 5, 8, 16, 31, r.randint(0, 200))))
    put(0x368, 'i', r.choice((0, 1, 1, 2)))
    put(0x36c, 'i', nl)
    put(0x5b0, 'b', r.choice((0, 0, 1)))
    put(0x5b1, 'b', r.choice((0, 1, 1)))
    put(0x5b4, 'i', r.choice((-1, 0, 1, 2, 3, 7)))
    put(0x0, 'b', r.choice((0, 2, 3, 0xa, 0xb, r.getrandbits(4))))
    put(0x4, 'i', r.choice((0, 14, 15, 899, 900, 54000, r.randint(0, 200000), -15)))
    put(0x8, 'i', r.choice(tuple(range(16)) + (30, -1)))
    put(0xc34, 'i', r.randint(0, 64))
    put(0xdc10, 'i', r.choice((0, 0x57d, 0xc8, 7)))
    sents = []
    for i in range(16):
        b = 0x5c0 + 0x48 * i
        if r.random() < 0.75:
            sents.append([])
            continue
        n = r.choice((0, 1, 2, 3, 5, 8))
        sents.append([_short(r).hex() for _ in range(n)])
        for off, v in ((0, r.choice((0, 1, 1, 2, 2, 3, 3, 4))), (8, r.randint(0, 60)), (0xc, n),
                       (0x10, r.choice((1, 10, 30, 60, 0))), (0x18, r.choice((1, 10, 30, 60, 0))),
                       (0x1c, r.choice((0, 1, 2, 3))), (0x20, r.choice((0, 1, 2, 3))),
                       (0x24, r.choice((0, 2, 4, 8))), (0x28, r.choice((0, 40, 120, 320))),
                       (0x2c, r.choice((0, 40, 100, 200))), (0x30, r.choice((160, 320, 560, 640))),
                       (0x34, r.choice((24, 48, 100, 200))), (0x38, r.getrandbits(32)), (0x3c, r.getrandbits(32))):
            put(b + off, 'i', v)
    st['fc'] = {'words': words, 'lines': [x.hex() for x in lines],
                'name': r.choice((b'', _short(r), b'Bartz')).hex(), 'sentences': sents}
    body = []
    for _ in range(r.choice((1, 2, 3, 5))):
        k = r.choice(FIELD_OPS + ('message', 'message', 'sentence', 'timer'))
        if k in ('mtext', 'mname', 'micon', 'mwindow'):
            body.append([k, r.choice((0, 0, 16, -8)), r.choice((0, 0x124, 40))])
        else:
            body.append([k])
    ops = []
    st['fc']['messages'] = {}
    if r.random() < 0.35:                              # a new message first, then its frames
        msgs = st['fc']['messages']
        for _ in range(r.choice((1, 2))):
            key = (r.choice((0, 0, 1)), r.randrange(4))
            msgs[f'{key[0]},{key[1]}'] = [_message(r).hex(), r.choice((b'', _short(r), b'Bartz')).hex()]
            ops.append(['setmsg', key[0], key[1], r.choice((0, 1, 1, 2)), r.choice((0, 30)),
                        r.choice((0, 1, 2, 0)), r.choice((0, 2, 4, 0x20, 0x60, 6)), r.choice((0, 8, 6)),
                        r.choice((0, 1)), r.choice((0, 0, 1))])
        if r.random() < 0.5:
            body = [['message']] + body
    ops += list(body)
    for _ in range(r.choice((1, 1, 2))):
        ops.append(['sync', 1])
        if r.random() < 0.4:
            ops.append(['set', '0x35c', 'i', r.choice((1, 2, 4, 10))])
        if r.random() < 0.3:
            ops.append(['set', '0x360', 'i', r.randint(0, 64)])
        ops += [list(op) for op in body]
    return {'case': 'field', 'state': st, 'args': {'ops': ops}}


def edge_utf8(r):
    """Every lead-byte class boundary under each helper (0xF8..0xFB not under ``GetUTF8Char``,
    undefined there), a walk into 0xFE, and French word ends (type 2: « and » , ! ? : ; kept
    with the word)."""
    ops = []
    for b in (0x7f, 0x80, 0xbf, 0xc0, 0xc1, 0xc2, 0xdf, 0xe0, 0xef, 0xf0, 0xf7, 0xf8, 0xfb, 0xfc, 0xfd,
              0xfe, 0xff):
        t = (bytes([b, 0x80, 0x81, 0x82, 0x83, 0x84, 0x85]) + b'ABCDEFGHIJ').hex()
        ops += [['size', t, 0], ['len', t, 0], ['ptr', t, 0, 1], ['ptr', t, 0, 2]]
        if not 0xf8 <= b <= 0xfb:
            ops += [['char', t, 0], ['charat', t, 0, 1], ['wordend', t, 0, 1], ['wordend', t, 0, 2]]
    ops += [['charat', b'ab\xfecd'.hex(), 0, k] for k in (1, 2, 3)]
    fr = 'mot « guillemets » ! fin ? oui : non ; x @y -z » w « b c\nnext «a'.encode()
    starts = [i for i in range(len(fr)) if not 0x80 <= fr[i] < 0xc0]
    ops += [['wordend', fr.hex(), i, lang] for lang in (2, 1) for i in starts]
    return {'case': 'utf8', 'state': {}, 'args': {'ops': ops}}


def _cjk(k0, n):
    return ''.join(chr(0x4e00 + k) for k in range(k0, k0 + n)).encode()


def edge_font_queue(r):
    """The glyph queue filling up: 199 new characters, then one more (the 200th fits), then
    another (dropped); then created and drawn."""
    case = gen_font(r)
    case['state']['scale'] = 1.0
    q = [_cjk(0, 199), _cjk(199, 1), _cjk(200, 1)]
    case['args']['ops'] = [['create', 12]] + [['check', s.hex(), len(s), 0] for s in q] + \
        [['sync', 1], ['width', _cjk(195, 6).hex()], ['sync', 1], ['width', _cjk(195, 6).hex()]]
    return case


def edge_font_lru(r):
    """The 200-glyph cache full, hits on its tail, middle and head, then new characters
    evicting from the tail; sizes of the empty string."""
    case = gen_font(r)
    case['state']['scale'] = 1.0
    all200 = _cjk(0, 200)
    oldest, mid, newest = _cjk(0, 1), _cjk(100, 1), _cjk(199, 1)
    case['args']['ops'] = [['create', 12], ['width', all200.hex()], ['sync', 1],
                           ['width', oldest.hex()], ['width', mid.hex()], ['width', newest.hex()],
                           ['width', _cjk(1, 1).hex()], ['width', _cjk(300, 3).hex()], ['sync', 1],
                           ['width', _cjk(300, 3).hex()], ['width', _cjk(2, 3).hex()], ['sync', 1],
                           ['sizer', b''.hex(), 100, 1, 1],
                           ['sizer', b''.hex(), 100, 0, 0], ['width', all200.hex()]]
    return case


def edge_font_wrap1(r):
    """A wrap width of 1: every word is wider (the hang)."""
    case = gen_font(r)
    case['state']['scale'] = 1.0
    case['args']['ops'] = [['create', 12], ['width', b'ab'.hex()], ['sync', 1], ['sizer', b'ab'.hex(), 1, 1, 1]]
    return case


def edge_font_tiny(r):
    """A font of size 1: one-pixel cells and a view size of 0 (a height-cache key of 0.0);
    the glyph check on the empty string and on a 0xFC lead."""
    case = gen_font(r)
    case['state']['scale'] = 1.0
    case['state']['java'].update(k=1.2, c=1.0)            # height 2 at 1 px: ratio 0.5
    case['args']['ops'] = [['create', 1], ['width', b'Ab'.hex()], ['sync', 1],
                           ['draw', b'Ab'.hex(), 10, 10, 0xffffffff, 1], ['sync', 1], ['setsize', 1],
                           ['setsize', 12], ['setsize', 1], ['check', b''.hex(), 0, 1],
                           ['check', b'a\xfcb'.hex(), 3, 0], ['sync', 1]]
    return case


def edge_game(r):
    """Edges a random draw can miss: every language type of ``IsSmallFontUseLanguage``;
    ``GetNumberString`` with one digit, 0 unpadded, no digits, the top digits cut off."""
    case = gen_game(r)
    ops = [['small', lang] for lang in (0, 1, 2, 3, 5, 8, 9, -1, 33)]
    ops += [['numstr', n, d, p] for n, d, p in ((0, 3, 0), (0, 1, 0), (0, 0, 1), (7, 1, 0), (5, 1, 1),
                                                (-3, 1, 0), (10, 2, 0), (100, 3, 0), (1234, 2, 0),
                                                (-2 ** 31, 10, 1))]
    case['args']['ops'] = ops
    return case


def edge_game_long(r):
    """``GetNumberString`` into its 0x40-byte buffer with 9-byte digit strings (a negative
    number's digits are the entries below 0xE6): 63 bytes fit, the 64th aborts
    ``__strcat_chk``."""
    case = gen_game(r)
    sm = case['state']['gc']['sysmes']
    for k in range(-9, 10):
        sm[str(0xe6 + k)] = (b'#' * 7 + b'%+d' % k).hex()
    case['args']['ops'] = [['numstr', 1234567, 7, 1], ['numstr', 0, 7, 1], ['numstr', -1234567, 7, 1]]
    return case


def edge_game_empty(r):
    """The empty string through the line count, the line split and the multi-line draw."""
    case = gen_game(r)
    case['args']['ops'] = [['sync', 1], ['lines', '', 100], ['parse', '', 100], ['multi', '', 10, 10, 0, 100],
                           ['multi5', '', 10, 10, 0x10, 100], ['lines', '', -1]]
    return case


def edge_field_wide(r):
    """Lines wider than the 0x18C-unit text area, centred and right-aligned (a negative
    margin); the money window with an empty currency string."""
    case = gen_field(r)
    st = case['state']
    const = bytearray.fromhex(st['gc']['const'])
    const[0x70] = 3
    st['gc']['const'] = bytes(const).hex()
    st['gc']['sysmes']['203'] = ''
    st['fc']['lines'] = [(b'W' * 40).hex(), (b'W' * 41 + b'i').hex(), (b'Wi' * 23).hex(), b'x'.hex()]
    w = st['fc']['words']
    for off, v in ((0x340, 3), (0x354, 0), (0x358, 3), (0x36c, 4), (0x35c, 0), (0x360, 0), (0x368, 1)):
        w[f'{off:#x}'] = ['i', v]
    w['0x5b0'] = ['b', 1]
    case['args']['ops'] = _edge_ops([[('0x350', 'i', f)] for f in (2, 4, 0x22)], [['mtext', 0, 0x124]]) + \
        [['money'], ['sync', 1], ['money']]
    return case


def edge_field(r):
    """``DrawMapName`` on names that start with, are, or double the newline ``MesCut`` drops."""
    case = gen_field(r)
    case['state']['gc']['maps'] = [b''.hex(), b'\nAB'.hex(), b'\n'.hex(), b'A\n\nB'.hex()]
    w = case['state']['fc']['words']
    w['0x5b1'] = ['b', 1]
    w['0x5b4'] = ['i', 1]
    ops = [['sync', 1], ['mapname']]
    for i in (1, 2, 3):
        ops += [['set', '0x5b4', 'i', i], ['mapname'], ['sync', 1], ['mapname']]
    case['args']['ops'] = ops
    return case


def _edge_ops(sets, draws):
    """Each word assignment, then *draws* before and after a ``Sync(true)``."""
    ops = [['sync', 1]]
    for s in sets:
        ops += [['set'] + list(x) for x in s] + [list(d) for d in draws] + [['sync', 1]] + [list(d) for d in draws]
    return ops


def edge_field_align(r):
    """``DrawMessageText`` on a full page (3 lines) in every alignment bit, bit 0 alone
    included."""
    case = gen_field(r)
    st = case['state']
    const = bytearray.fromhex(st['gc']['const'])
    const[0x70] = 3
    st['gc']['const'] = bytes(const).hex()
    st['fc']['lines'] = [_short(r).hex() for _ in range(4)]
    w = st['fc']['words']
    for off, v in ((0x340, 3), (0x354, 0), (0x358, 3), (0x36c, 4), (0x35c, 0), (0x360, 0)):
        w[f'{off:#x}'] = ['i', v]
    case['args']['ops'] = _edge_ops([[('0x350', 'i', f)] for f in (1, 5, 0x21, 0x41, 0x20, 0x40, 0x60, 3)],
                                    [['mtext', 0, 0x124]])
    return case


def edge_field_short(r):
    """A one-line page under the vertical alignment bits (0x20 centre, 0x40 bottom) and
    bit 0 beside them."""
    case = edge_field_align(r)
    st = case['state']
    w = st['fc']['words']
    for off, v in ((0x358, 1), (0x36c, 1)):
        w[f'{off:#x}'] = ['i', v]
    st['fc']['lines'] = st['fc']['lines'][:1]
    case['args']['ops'] = _edge_ops([[('0x350', 'i', f)] for f in (1, 0x21, 0x41, 0x61, 0x20, 0x40)],
                                    [['mtext', 0, 0x124]])
    return case


def edge_field_typed(r, abort=False):
    """The line being typed longer than ``DrawMessageText``'s zeroed 0x80-byte buffer: −1, 0x7D
    and 0x7E typed bytes fit with their terminator (*abort*: 0x80 aborts ``__memcpy_chk``;
    0x7F fills the buffer and leaves it unterminated — undefined, not generated)."""
    case = gen_field(r)
    st = case['state']
    const = bytearray.fromhex(st['gc']['const'])
    const[0x70] = 3
    st['gc']['const'] = bytes(const).hex()
    st['fc']['lines'] = [_short(r).hex(), (b'A' * 0x90).hex()]
    w = st['fc']['words']
    for off, v in ((0x340, 1), (0x354, 0), (0x358, 1), (0x36c, 2), (0x350, 0)):
        w[f'{off:#x}'] = ['i', v]
    case['args']['ops'] = _edge_ops([[('0x35c', 'i', n)] for n in ((0x80,) if abort else (-1, 0x7d, 0x7e))],
                                    [['mtext', 0, 0x124]])
    return case


def edge_field_typed_abort(r):
    return edge_field_typed(r, True)


def edge_field_money(r):
    """``DrawMoneyWindow`` at every message position."""
    case = gen_field(r)
    case['state']['fc']['words']['0x5b0'] = ['b', 1]
    case['args']['ops'] = _edge_ops([[('0x368', 'i', p)] for p in (0, 1, 2, 3)], [['money']])
    return case


def edge_field_timer(r):
    """``DrawTimer``'s slide-in animation at each phase boundary."""
    case = gen_field(r)
    w = case['state']['fc']['words']
    w['0x0'] = ['b', 0xa]
    w['0x4'] = ['i', 54321]
    case['args']['ops'] = _edge_ops([[('0x8', 'i', a)] for a in (0, 4, 5, 9, 10, 14, 15, -1)] +
                                    [[('0x0', 'b', 0xb), ('0x8', 'i', 12)]], [['timer']])
    return case


def _edge_sentence(r, lang):
    case = gen_field(r)
    st = case['state']
    st['gc'].update({'lang': lang, 'scene': 0xe})
    w = st['fc']['words']
    w['0xdc10'] = ['i', 0x57d]
    sents = [[] for _ in range(16)]
    for i, (state, t, mode, f10) in enumerate(((2, 10, 0, 30), (3, 7, 1, 30), (1, 68, 1, 48))):
        b = 0x5c0 + 0x48 * i
        sents[i] = [_short(r).hex() for _ in range(2)]
        for off, v in ((0, state), (8, t), (0xc, 2), (0x10, f10), (0x18, 30), (0x1c, mode), (0x20, i % 3),
                       (0x24, 2), (0x28, 40), (0x2c, 40 + 60 * i), (0x30, 320), (0x34, 48),
                       (0x38, 0xffffff), (0x3c, 0x204060)):
            w[f'{b + off:#x}'] = ['i', v]
    for i in range(3, 16):
        w[f'{0x5c0 + 0x48 * i:#x}'] = ['i', 0]
    st['fc']['sentences'] = sents
    case['args']['ops'] = [['sync', 1], ['sentence'], ['sync', 1], ['sentence']]
    return case


def edge_field_sentence1(r):
    """``DrawSentence`` with the small font (language type 1, scene 0xE, event 0x57D); a box
    scrolling out, and one scrolling in with its first line exactly at the box's top."""
    return _edge_sentence(r, 1)


def edge_field_sentence2(r):
    """The same in language type 2."""
    return _edge_sentence(r, 2)


EDGES = {'utf8': (edge_utf8,), 'font': (edge_font_queue, edge_font_lru, edge_font_wrap1, edge_font_tiny),
         'game': (edge_game, edge_game_long, edge_game_empty),
         'field': (edge_field, edge_field_align, edge_field_typed, edge_field_typed_abort, edge_field_money,
                   edge_field_timer, edge_field_sentence1, edge_field_sentence2, edge_field_wide,
                   edge_field_short)}


def _arm_field_env(o, case, pad=0):
    st = case['state']
    g, fp, gc = _arm_text_env(o, case)
    gs = st['gfx']
    o.write(g + G_ORIGIN, struct.pack('<4f', *(list(gs['origin']) + list(gs['viewport']))))
    o.write(g + G_RATIO, struct.pack('<2f', *gs['ratio']))
    o.w64(g + G_RT, 0)
    c = st['gc']
    sysmes = {int(k): bytes.fromhex(v) for k, v in c['sysmes'].items()}
    const = o.alloc(0x110)
    o.write(const, bytes.fromhex(c['const']))
    o.w64(gc + GC_CONST, const)
    o.w32(gc + GC_SCENE, c['scene'])
    maps = [bytes.fromhex(m) for m in c['maps']]
    mt = o.alloc(8 * len(maps) + 8)
    for k, m in enumerate(maps):
        o.w64(mt + 8 * k, _put_str(o, m))
    o.w64(gc + GC_MAPS, mt)
    o.w32(gc + GC_MAPS + 0x10, len(maps))
    R = o.retval
    R[GC_ + '8GetMoneyEv'] = lambda a: c['money'] & 0xffffffff
    R[GC_ + '16GetSystemMessageEi'] = lambda a: _put_str(o, sysmes.get(o.s32(a[1]), b''))
    R[GC_ + '6GetSinEi'] = lambda a: _syn_sin(a[1]) & 0xffffffff
    msgs = st['fc'].get('messages', {})
    R[FC_ + '14GetMessageDataEii'] = lambda a: _put_str(o, bytes.fromhex(msgs[f'{o.s32(a[1])},{o.s32(a[2])}'][0]))
    R[FC_ + '18GetMessageNameDataEii'] = lambda a: _put_str(o, bytes.fromhex(msgs[f'{o.s32(a[1])},{o.s32(a[2])}'][1]))
    R['_ZN3App17setMemoryListTypeEi'] = lambda a: 0
    R['_ZN3App19resetMemoryListTypeEv'] = lambda a: 0

    def strstr(a):
        h, n = _cstr(o, a[0]), _cstr(o, a[1])
        p = h.find(n)
        return 0 if p < 0 else a[0] + p
    R['strstr'] = strstr
    R[GC_ + '10DrawWindowEP13MtxGraphics3Diiiii'] = lambda a: o.gl.append(
        ['DrawWindow'] + [o.s32(a[k]) for k in range(2, 7)]) or 0
    R[GC_ + '8DrawIconEP13MtxGraphics3Diffiiii'] = lambda a: o.gl.append(
        ['DrawIcon', o.s32(a[2]), GO._hx(o.sbits(0)), GO._hx(o.sbits(1))] + [o.s32(a[k]) for k in range(3, 7)]) or 0
    R[GC_ + '11GetIconSizeEiRiS0_'] = lambda a: o.gl.append(['GetIconSize', o.s32(a[1])]) or 0
    R['_ZN10MenuWidget4DrawER13MtxGraphics3D'] = lambda a: o.gl.append(['MenuWidget::Draw']) or 0

    def memcpy_chk(a):
        if a[2] > a[3]:
            raise _Hang()
        o.write(a[0], o.read(a[1], a[2]))
        return a[0]
    R['__memcpy_chk'] = memcpy_chk
    fs = st['fc']
    fc = o.alloc(0x10000)
    for off, (kind, v) in fs['words'].items():
        (o.w8 if kind == 'b' else o.w32)(fc + int(off, 16), v & (0xff if kind == 'b' else 0xffffffff))
    lines = [bytes.fromhex(x) for x in fs['lines']]
    la = o.alloc(8 * len(lines) + 8)
    for k, x in enumerate(lines):
        o.w64(la + 8 * k, _put_str(o, x))
    o.w64(fc + 0x370, la)
    o.w64(fc + 0x378, _put_str(o, bytes.fromhex(fs['name'])))
    for i, sl in enumerate(fs['sentences']):
        sa = o.alloc(8 * len(sl) + 8 + pad)
        for k, x in enumerate(sl):
            o.w64(sa + 8 * k, _put_str(o, bytes.fromhex(x)))
        o.w64(fc + 0xa40 + 8 * i, sa)
    o.w64(fc + 0xfc00, o.alloc(0x100))
    return g, fp, gc, fc


def arm_field(o, case, max_ins=40_000_000):
    g, fp, gc, fc = _arm_field_env(o, case)
    ret = []
    for op in case['args']['ops']:
        k, a = op[0], op[1:]
        n0 = len(ret)
        try:
            if k == 'sync':
                o.call(o.syms[SYM['sync']], fp, a[0], max_ins=max_ins); ret.append(None)
            elif k == 'set':
                (o.w8 if a[1] == 'b' else o.w32)(fc + int(a[0], 16), a[2] & (0xff if a[1] == 'b' else 0xffffffff))
                ret.append(None)
            elif k == 'starty':
                ret.append(o.s32(o.call(o.syms[FSYM[k]], fc, max_ins=max_ins)))
            elif k == 'setmsg':                          # 7 ints in w1..w7, the two bools on the stack
                o.draw_calls, o.draw_limit = 0, 2000
                try:
                    _call_stack(o, FSYM[k], [fc] + list(a[:7]), list(a[7:]), max_ins)
                finally:
                    o.draw_limit = None
                n = o.r32(fc + 0x36c, True)
                arr = o.r64(fc + 0x370)
                lines = [_cstr(o, o.r64(arr + 8 * i)).hex() if o.r64(arr + 8 * i) else None for i in range(max(0, n))]
                ret.append([[o.r32(fc + off, True) for off in range(0x340, 0x370, 4)], lines,
                            _cstr(o, o.r64(fc + 0x378)).hex()])
            else:
                o.call(o.syms[FSYM[k]], fc, g, *a, max_ins=max_ins)
                if o.uc.reg_read(_PC) != _SENT:
                    raise _Hang()
                ret.append(None)
        except _Hang:
            del ret[n0:]
            ret.append('hang')
            break
    if 'hang' in ret:
        return {'ret': ret}
    return {'ret': ret, 'gl': o.gl, 'java': o.java,
            'gfx': dict(GO.snapshot(o, g), scissor=o.r8(g + G_SCISSOR), sidx=o.r32(g + G_SIDX, True)),
            'colour': [o.r32(g + GO.F_COLOUR), o.r32(gc + GC_COLOUR)],
            'font': font_state(o, fp), 'null': len(o.null_hits)}


# ======================================================================= family script ===
# ScriptSentence / MoveSentence / IsSentenceActive / the releases and inits (0.37.0) on the field
# family's world, then DrawSentence; KeyTrigger / the touch press answered per op, AddTrigger
# and GetMessageData(int) logged; the string tables read back through the allocator's sizes.
SSYM = {'script': FC_ + '14ScriptSentenceEPc', 'smove': FC_ + '12MoveSentenceEv',
        'sactive': FC_ + '16IsSentenceActiveEv', 'srelease': FC_ + '15ReleaseSentenceEPi',
        'sreleaseall': FC_ + '15ReleaseSentenceEv', 'sinit': FC_ + '12InitSentenceEv',
        'sinfo': FC_ + '16InitSentenceInfoEv', 'sentence': FSYM['sentence']}
SNATIVE = tuple(SSYM.values()) + ('_Z13GetBuffToWordPci', GC_ + '16CalcStrLineCountER7MtxFontPKci',
                                  GC_ + '21CreateStrParseMessageER7MtxFontPKciPS3_')


def _script_buf(r, n_msgs):
    """A sentence record of op 0x01 (0x19 bytes)."""
    b = bytearray(r.getrandbits(8) for _ in range(0x19))

    def w(off, v):
        b[off], b[off + 1] = v >> 8 & 0xff, v & 0xff
    w(1, r.randrange(max(n_msgs, 1)) if r.random() < 0.95 else r.randrange(0x10000))
    w(3, r.choice((0, 1, 2, 10, 30, 60, 255, 0x8000)))
    w(5, r.choice((0, 0, 1, 5, 30, 120)))
    b[7] = r.choice((0, 1, 2, 2, 3))
    b[8] = r.choice((0, 1, 2))
    b[9] = r.choice((0, 2, 4, 8))
    w(10, r.choice((0, 40, 120, 320, 0xfff0)))
    w(12, r.choice((0, 40, 100, 200)))
    w(14, r.choice((0, 24, 80, 160, 320, 560, 640, 0xffff)))
    w(16, r.choice((24, 48, 100, 200, 0)))
    b[0x12] = r.choice((0, 0, 1, 0x80))
    return bytes(b)


def gen_script(r):
    case = gen_field(r)
    st = case['state']
    f = st['fc']
    for i in range(16):                                   # proper indices (now and then not)
        f['words'][f'{0x5bc + 0x48 * i:#x}'] = ['i', i if r.random() < 0.95 else r.randrange(16)]
    if r.random() < 0.3:
        f['words']['0x5b8'] = ['b', r.choice((0, 1))]
    n_msgs = r.choice((1, 3, 6))
    f['smsgs'] = {str(k): r.choice((_message(r), _short(r), b'', _short(r) + b'\n\n' + _short(r))).hex()
                  for k in range(n_msgs)}
    ops = []
    for _ in range(r.choice((2, 4, 8, 12))):
        k = r.random()
        if k < 0.35:
            ops.append(['script', _script_buf(r, n_msgs).hex()])
        elif k < 0.7:
            ops.append(['smove', int(r.random() < 0.3), int(r.random() < 0.15)])
        elif k < 0.75:
            ops.append(['sactive'])
        elif k < 0.8:
            ops.append(['srelease', r.randrange(16)])
        elif k < 0.83:
            ops.append(['sreleaseall'])
        elif k < 0.85:
            ops.append(['sinit'])
        elif k < 0.87:
            ops.append(['sinfo'])
        else:
            ops.append(['sentence'])
    if r.random() < 0.7:
        ops += [['sync', 1], ['sentence']]
    return {'case': 'script', 'state': st, 'args': {'ops': ops}}


def edge_script_full(r):
    """Seventeen ScriptSentence calls: the sixteenth fills the last box, the seventeenth finds
    none (NULL, FC+0x5b8 still set); IsSentenceActive then true."""
    case = gen_script(r)
    f = case['state']['fc']
    for i in range(16):
        f['words'][f'{0x5c0 + 0x48 * i:#x}'] = ['i', 0]
    case['args']['ops'] = [['script', _script_buf(r, len(f['smsgs'])).hex()] for _ in range(17)] + [
        ['sactive'], ['smove', 0, 0], ['sync', 1], ['sentence']]
    return case


def edge_script_closing(r):
    """Sixteen captions shown at once for one frame (no frames in, one shown, no way out): after
    the first move every next state is 0 while the states are still 2 — ``IsSentenceActive``
    reads the states, not the next states —; the second move closes them all, the third clears."""
    case = gen_script(r)
    f = case['state']['fc']
    for i in range(16):
        f['words'][f'{0x5bc + 0x48 * i:#x}'] = ['i', i]
        f['words'][f'{0x5c0 + 0x48 * i:#x}'] = ['i', 0]
    b = bytearray(_script_buf(r, len(f['smsgs'])))
    b[3:7] = bytes((0, 0, 0, 1))
    b[7] = 0
    b[14:16] = bytes((1, 0x40))                       # a 320-unit box (no word wider than it)
    case['args']['ops'] = [['script', bytes(b).hex()]] * 16 + [
        ['sactive'], ['smove', 0, 0], ['sactive'], ['smove', 0, 0], ['sactive'], ['smove', 0, 0], ['sactive'],
        ['sync', 1], ['sentence']]
    return case


EDGES['script'] = (edge_script_full, edge_script_closing)


#: zeros after every string table: a slot whose count passes its table's end (an index word that is
#: not the slot's number) reads NULLs there, not the next allocation (the model stops at the end)
TABLE_PAD = 0x400


def arm_script(o, case, max_ins=40_000_000):
    from unicorn import UcError
    g, fp, gc, fc = _arm_field_env(o, case, TABLE_PAD)
    st = case['state']
    f = st['fc']
    sizes = {o.r64(fc + 0xa40 + 8 * i): len(sl) for i, sl in enumerate(f['sentences'])}
    R = o.retval
    new0 = R['_Z7_MALLOCi']

    def malloc(a):
        p = new0([(a[0] & 0xffffffff) + TABLE_PAD] + list(a[1:]))
        sizes[p] = (a[0] & 0xffffffff) // 8
        return p
    R['_Z7_MALLOCi'] = malloc
    msgs = {int(k): bytes.fromhex(v) for k, v in f.get('smsgs', {}).items()}
    calls = []

    def message(a):
        i = o.s32(a[1])
        calls.append(['GetMessageData', i])
        return _put_str(o, msgs.get(i, b''))
    R[FC_ + '14GetMessageDataEi'] = message
    R[FC_ + '10AddTriggerEii'] = lambda a: calls.append(['AddTrigger', o.s32(a[1]), o.s32(a[2])]) or 0
    touch = o.alloc(0x40)
    R['_Z12GetTouchInfov'] = touch
    labels = {}

    def free(a):                                      # the string tables' frees, by table / line
        if a[0] in labels:
            calls.append(['_FREE'] + labels.pop(a[0]))
        return 0
    free0 = R.get('_Z5_FREEPv')
    R['_Z5_FREEPv'] = free
    native0 = o.native
    o.native = tuple(native0) + SNATIVE
    ret = []
    try:
        for op in case['args']['ops']:
            k, a = op[0], op[1:]
            n0 = len(ret)
            labels.clear()
            for i in range(16):
                p = o.r64(fc + 0xa40 + 8 * i)
                if p:
                    labels[p] = [i]
                    for j in range(sizes.get(p, 0)):
                        q = o.r64(p + 8 * j)
                        if q:
                            labels[q] = [i, j]
            try:
                if k == 'sync':
                    o.call(o.syms[SYM['sync']], fp, a[0], max_ins=max_ins); ret.append(None)
                elif k == 'script':
                    buf = bytes.fromhex(a[0])
                    p = o.alloc(len(buf) + 16)
                    o.write(p, buf)
                    v = o.call(o.syms[SSYM[k]], fc, p, max_ins=max_ins)
                    ret.append(0 if v == 0 else v - fc)
                elif k == 'smove':
                    R[GC_ + '10KeyTriggerEi'] = lambda aa, key=a[0]: int(bool(key) and aa[1] == 0x1f03fe)
                    o.w8(touch + 0x10, a[1])
                    o.call(o.syms[SSYM[k]], fc, max_ins=max_ins); ret.append(None)
                elif k == 'sactive':
                    ret.append(o.call(o.syms[SSYM[k]], fc, max_ins=max_ins) & 1)
                elif k == 'srelease':
                    o.call(o.syms[SSYM[k]], fc, fc + 0x5bc + 0x48 * a[0], max_ins=max_ins); ret.append(None)
                elif k == 'sentence':
                    o.call(o.syms[SSYM[k]], fc, g, max_ins=max_ins); ret.append(None)
                else:
                    o.call(o.syms[SSYM[k]], fc, max_ins=max_ins); ret.append(None)
                if o.uc.reg_read(_PC) != _SENT or o.null_hits:       # the budget ran out / a NULL read
                    raise _Hang()
            except (_Hang, UcError):
                del ret[n0:]
                ret.append('hang')
                break
    finally:
        o.native = native0
        R['_Z5_FREEPv'] = free0
    if 'hang' in ret:
        return {'ret': ret}
    tables = []
    for i in range(16):
        p = o.r64(fc + 0xa40 + 8 * i)
        if p == 0:
            tables.append(None)
            continue
        out = []
        for j in range(sizes.get(p, 0)):
            q = o.r64(p + 8 * j)
            out.append(None if q == 0 else _cstr(o, q).hex())
        tables.append(out)
    return {'ret': ret, 'sent': [o.r8(fc + 0x5b8)] + [o.r32(fc + off, True) for off in range(0x5bc, 0xa40, 4)],
            'tables': tables, 'calls': calls, 'gl': o.gl, 'java': o.java, 'font': font_state(o, fp),
            'null': len(o.null_hits)}


# ======================================================================= driver ===
GEN = {'utf8': gen_utf8, 'font': gen_font, 'gfx': gen_gfx, 'game': gen_game, 'field': gen_field,
       'script': gen_script}
ARM = {'utf8': arm_utf8, 'font': arm_font, 'gfx': arm_text, 'game': arm_text, 'field': arm_field,
       'script': arm_script}
MODEL = {'utf8': model_utf8, 'font': model_font, 'gfx': model_text, 'game': model_text, 'field': model_field,
         'script': model_script}


def run(o, case):
    return ARM[case['case']](o, case), MODEL[case['case']](case)


def _diff_keys(got, exp):
    out = {}
    for k in set(got) | set(exp):
        if got.get(k) != exp.get(k):
            a, b = got.get(k), exp.get(k)
            if isinstance(a, list) and isinstance(b, list):
                i = next((j for j in range(min(len(a), len(b))) if a[j] != b[j]), min(len(a), len(b)))
                out[k] = (i, a[i:i + 2], b[i:i + 2], len(a), len(b))
            else:
                out[k] = (str(a)[:300], str(b)[:300])
    return out


def cmd_diff(o, a):
    fams = a.family.split(',') if a.family else list(GEN)
    bad = 0
    for fam in fams:
        r = random.Random(f'{a.seed}:{fam}')
        ok = 0
        first = None
        edges = [f(random.Random(f'{a.seed}:{fam}:edge{k}')) for k, f in enumerate(EDGES.get(fam, ()))]
        n = a.n + len(edges)
        for i in range(n):
            case = GEN[fam](r) if i < a.n else edges[i - a.n]
            got, exp = run(o, case)
            if got == exp:
                ok += 1
            elif first is None:
                first = (i, _diff_keys(got, exp))
        bad += n - ok
        print(f'{fam:10s} {ok}/{n} match' + (f' ({len(edges)} edge cases)' if edges else ''))
        if first:
            print('   first:', first)
    return bad


EXPORT_N = {'utf8': 150, 'font': 120, 'gfx': 120, 'game': 120, 'field': 150, 'script': 150}


def cmd_export(o, a):
    from ffd.text import vectors as TV
    with open(a.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': TV.SCHEMA,
           'about': 'Synthetic strings, fonts (a made-up Java getFontHeight / drawFont), graphics states, '
                    'GameClass / FieldClass words and programs + what the ORIGINAL FFD Android text routines do '
                    '(libjniproxy.so arm64 under Unicorn, tools/text_oracle.py): return values, GL calls (windows '
                    'and icons as recorded calls), the font and graphics state, the JNI calls; an output over '
                    '16000 JSON characters is stored as {"sha256", "n"} of its canonical JSON. No game data. '
                    'Replay: ffd.text.vectors.replay, tests/test_text_layout.py.',
           'so_sha256': sha, 'seed': a.seed, 'vectors': []}
    for fam in (a.family.split(',') if a.family else GEN):
        r = random.Random(f'{a.seed}:{fam}')
        edges = [f(random.Random(f'{a.seed}:{fam}:edge{k}')) for k, f in enumerate(EDGES.get(fam, ()))]
        for i in range(EXPORT_N[fam] + len(edges)):
            case = GEN[fam](r) if i < EXPORT_N[fam] else edges[i - EXPORT_N[fam]]
            got, exp = run(o, case)
            if got != exp:
                raise SystemExit(f'model disagrees with ARM on {fam}: {_diff_keys(got, exp)}')
            got.pop('null', None)
            case['expect'] = TV.compact(json.loads(json.dumps(got)))
            ok, mine = TV.replay(json.loads(json.dumps(case)))
            if not ok:
                raise SystemExit(f'ffd.text.vectors disagrees on a {fam} case')
            out['vectors'].append(case)
    if a.family and os.path.isfile(a.out):           # keep the other families' vectors
        with open(a.out) as fh:
            old = json.load(fh)
        keep = [v for v in old['vectors'] if v['case'] not in a.family.split(',')]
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
    d.add_argument('--n', type=int, default=200)
    d.add_argument('--family', default='')
    d.add_argument('--seed', default='20261027')
    e = sub.add_parser('export-vectors')
    e.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures', 'text_vectors.json'))
    e.add_argument('--seed', default='20261027')
    e.add_argument('--family', default='', help='only these families (the rest of an existing file is kept)')
    a = ap.parse_args(argv)
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn + pyelftools (pip install unicorn pyelftools)')
    o = TextOracle(a.so)
    if a.cmd == 'diff':
        return 1 if cmd_diff(o, a) else 0
    return cmd_export(o, a)


if __name__ == '__main__':
    sys.exit(main())
