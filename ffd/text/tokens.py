"""FFD Android message tokens: ``<tag n>`` substitution, the user-member strings and the
width-split helpers of ``GameClass`` (``libjniproxy.so``), on the GameClass image.

A system / layout string may carry tags: ``<name><number>`` (nestable: ``<cha<tmp3>>``), ``name``
one of :data:`TAGS`.  ``StrParseMessageOneLine`` expands every tag of a string;
``StrParseLine`` / ``StrParseMessage`` do it line by line.  Every concatenation goes through
``GameClass::_sprintf("%s%s", …)`` — the 0x200-byte buffer at GameClass+0x7c030 (a result of
0x200 bytes or more aborts ``__vsprintf_chk``).

* The tag name is the **first of** :data:`TAGS` **found anywhere** in the tag body
  (``strstr``), and the number is the body **after as many bytes as that name has** —
  wherever the name stood — read by ``ATOI`` (digits only; anything else gives 0, and an
  unknown body skips 1 byte: the 0xFF before the table).
* ``StrGetTagEnd`` finds the ``>`` that closes the tag (depth counting), or the string's end.
* ``GetUserMemberString(k)`` (layout kind 5) formats the member set by ``SetUserMember``:
  names, levels, HP / MP, job levels and points, the "--" / "----" placeholders.

Values the menus take from elsewhere — ``FieldClass::GetReferenceVariable`` (tag ``tmp``) and
``BattleClass::BSC_GetValue`` (tags ``blv`` / ``bsv``) — are injected (``Game.ref_var``,
``Game.bsc_value``).
"""

from __future__ import annotations

from typing import Callable, List, Optional, Sequence

from ..menus.mem import GC_BASE, Mem
from .layout import c_format

TAGS = ('tmp', 'cha', 'par', 'ite', 'job', 'abc', 'abp', 'mag', 'blv', 'bsv', 'usv', 'usm')

# GameClass offsets
GC_SYSMES = 0x4de00                 # char *[]: the system messages
GC_JOBS = 0x4ddd0                   # JOB_DATA[0x98]: +0 name, +0x2c s16 points per level, +0x91 flags
GC_MAGIC = 0x343c0                  # MAGIC_DATA[0x58]: +0 name
GC_CMD_ABIL = 0x343e8               # command abilities [0x30]: +0 name
GC_PAS_ABIL = 0x34410               # passive abilities [0x30]: +0 name
GC_MEMBERS, MEMBER_SIZE = 0x1a180, 0x4c4
GC_PARTY_SIDE, GC_PARTY = 0x21424, 0x21428
GC_ITEMS, ITEM_SIZE, ITEM_COUNT = 0x25380, 0x60, 0x280
GC_LEVELS = 0x213f8                 # u8[9] per level: BE u16, BE u16, u8, BE u32
GC_INTS = 0x4df80                   # int user values (SetUserValue)
GC_STRS = 0x4dfc0                   # char * user messages (SetUserMessage)
GC_MEMBER = 0x4e040                 # MEMBER_STATUS * (SetUserMember)
GC_ANIMS = 0x4e048                  # MtxAnmCtrl * (SetUserAnimation)
GC_SPRINTF, SPRINTF_SIZE = 0x7c030, 0x200
GC_WIDTH = 0x17584                  # the split width of GetTokenCount / SplitString
FC_IN_GC, BC_IN_GC = 0x350d0, 0x44d80

DASH2, DASH4 = b'--', b'----'
MAX_JOB_LEVEL = 0x14


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


class VsprintfAbort(RuntimeError):
    """``__vsprintf_chk``: the result does not fit the 0x200-byte buffer (the game aborts)."""


class Game:
    """The GameClass image in a :class:`Mem`, with the injected callees."""

    def __init__(self, mem: Mem, gc: int = GC_BASE,
                 ref_var: Optional[Callable[[int], int]] = None,
                 bsc_value: Optional[Callable[[int, int], int]] = None,
                 string_width: Optional[Callable[[bytes], int]] = None):
        self.mem, self.gc = mem, gc
        self.ref_var = ref_var or (lambda n: 0)           # GetReferenceVariable(fc, 0, 2, n)
        self.bsc_value = bsc_value or (lambda k, n: 0)    # BSC_GetValue(bc, k, n)
        self.string_width = string_width                  # GameClass::stringWidth (the font)

    # ------------------------------------------------------------ helpers ---
    def ptr(self, off: int) -> int:
        return self.mem.u64(self.gc + off)

    def sysmes(self, i: int) -> int:
        return self.mem.u64(self.ptr(GC_SYSMES) + 8 * i)

    def sprintf(self, fmt: bytes, args: Sequence) -> bytes:
        """``GameClass::_sprintf``: formatted into +0x7c030 (byte +0x7c22f cleared), a copy
        returned.  A NULL ``%s`` prints ``(null)``, as bionic does."""
        s = c_format(fmt, [b'(null)' if a is None else a for a in args])
        if len(s) + 1 > SPRINTF_SIZE:
            raise VsprintfAbort(f'_sprintf: {len(s)} bytes into a 0x200-byte buffer')
        self.mem.write(self.gc + GC_SPRINTF, s + b'\0')
        self.mem.w8(self.gc + GC_SPRINTF + SPRINTF_SIZE - 1, 0)
        return s

    def cstr_or_none(self, a: int) -> Optional[bytes]:
        return None if a == 0 else self.mem.cstr(a)

    def get_lv_param(self, level: int, k: int) -> int:
        """``GetLvParam(level, k)``: the 9-byte level row (k 0, 1 BE u16; 2 u8; 3 BE u32)."""
        if not 0 <= k < 4:
            return 0
        a = self.ptr(GC_LEVELS) + _s32(level * 9)
        m = self.mem
        if k == 0:
            return m.u8(a + 2) << 8 | m.u8(a + 3)
        if k == 1:
            return m.u8(a + 4) << 8 | m.u8(a + 5)
        if k == 2:
            return m.u8(a + 6)
        return _s32(m.u8(a + 7) << 24 | m.u8(a + 8) << 16 | m.u8(a + 9) << 8 | m.u8(a + 10))


# ------------------------------------------------------------------ tags ---
def atoi(s: bytes) -> int:
    """``ATOI``: leading decimal digits (32-bit wrapping); anything else first gives 0."""
    v = 0
    for c in s:
        if not 0x30 <= c <= 0x39:
            break
        v = _s32(v * 10 + c - 0x30)
    return v


def regular_to_type(s: bytes) -> int:
    """``StrRegularToType``: the first tag name contained anywhere in *s*, else −1."""
    for k, t in enumerate(TAGS):
        if t.encode() in s:
            return k
    return -1


def tag_end(s: bytes, i: int) -> int:
    """``StrGetTagEnd(s, i)``: the index of the ``>`` closing the tag whose body starts at
    *i* (counting nested ``<``), or the string's length."""
    n = len(s)
    r = i
    if i < n:
        depth = 1
        k = i
        r = n
        while k != n:
            c = s[k]
            if c == 0x3c:
                depth += 1
            elif c == 0x3e:
                depth -= 1
            else:
                k += 1
                continue
            if depth == 0:
                r = k
                break
            k += 1
    return min(max(r, i), n)


def get_regular_name(g: Game, kind: int, n: int) -> Optional[bytes]:
    """``StrGetRegularName(kind, n)``: what tag *kind* with number *n* stands for."""
    m, gc = g.mem, g.gc
    if not 0 <= kind <= 0xb:
        return b''
    if kind == 0:
        return g.sprintf(b'%d', [_s32(g.ref_var(n))])
    if kind in (1, 2):
        if kind == 2:
            side = m.s32(gc + GC_PARTY_SIDE)
            n = m.s32(gc + _s32(n * 4) + _s32(side * 0x20) + GC_PARTY)
        return m.cstr(gc + _s32(n * MEMBER_SIZE) + GC_MEMBERS)
    if kind == 3:
        if not 0 <= n < ITEM_COUNT:
            raise MemoryError('GetItemData Err! IndexOver (a NULL item)')
        return g.cstr_or_none(m.u64(gc + n * ITEM_SIZE + GC_ITEMS))
    if kind in (8, 9):
        return g.sprintf(b'%d', [_s32(g.bsc_value(3 if kind == 8 else 6, n))])
    if kind == 10:
        return g.sprintf(b'%d', [m.s32(gc + _s32(n * 4) + GC_INTS)])
    if kind == 11:
        return g.cstr_or_none(m.u64(gc + _s32(n * 8) + GC_STRS))
    table, stride = {4: (GC_JOBS, 0x98), 5: (GC_CMD_ABIL, 0x30), 6: (GC_PAS_ABIL, 0x30),
                     7: (GC_MAGIC, 0x58)}[kind]
    return g.cstr_or_none(m.u64(g.ptr(table) + n * stride))


def parse_regular(g: Game, body: bytes) -> Optional[bytes]:
    """``StrParseRegular``: the tag body → its value."""
    kind = regular_to_type(body)
    if kind < 0:
        # (an empty body copies 0 bytes and clears the byte before its 1-byte buffer; the
        # number it reads is never used)
        return b''
    return get_regular_name(g, kind, atoi(body[len(TAGS[kind]):]))


def parse_words(g: Game, s: bytes, i: int) -> Optional[bytes]:
    """``StrParseWords(s, i)``: the tag whose body starts at *i* (inner tags first)."""
    lt = s.find(b'<', i)
    e = tag_end(s, i)
    if lt < 0 or e <= lt:
        gt = s.find(b'>', i)
        if gt < 0:
            raise MemoryError('StrParseWords: no ">" (a negative copy)')
        body = s[i:gt]
    else:
        inner = parse_words(g, s, lt + 1)
        body = g.sprintf(b'%s%s', [s[i:lt], inner])
    return parse_regular(g, body)


def _parse_span(g: Game, s: bytes, i: int, end: int) -> bytes:
    acc: Optional[bytes] = b''
    while i < end:
        while True:
            lt = s.find(b'<', i)
            if i == lt:
                break
            j = end if lt == -1 else min(lt, end)
            acc = g.sprintf(b'%s%s', [acc, s[i:j]])
            i = j
            if end <= i:
                return acc
        acc = g.sprintf(b'%s%s', [acc, parse_words(g, s, i + 1)])
        i = tag_end(s, i + 1) + 1
    return acc


def parse_message_one_line(g: Game, s: bytes) -> bytes:
    """``StrParseMessageOneLine(s)``: every tag of *s* expanded."""
    return _parse_span(g, s, 0, len(s))


def parse_line(g: Game, s: bytes, i: int) -> bytes:
    """``StrParseLine(s, i)``: the line starting at *i* (up to its newline), expanded."""
    nl = s.find(b'\n', i)
    end = len(s) if nl < 0 else nl
    return _parse_span(g, s, i, end)


def parse_message(g: Game, s: bytes, i: int = 0) -> List[bytes]:
    """``StrParseMessage(s, i, out)``: the expanded lines from *i* on — as many as the
    newlines from *i* plus one (one for an *i* at or past the end)."""
    n = len(s)
    count = 0
    k = i
    while True:
        if n <= k:
            count = 1
            break
        nl = s.find(b'\n', k)
        count += 1
        if nl < 0:
            break
        k = nl + 1
    out = []
    for _ in range(count):
        out.append(parse_line(g, s, i))
        nl = s.find(b'\n', i)
        i = (len(s) if nl < 0 else nl) + 1
    return out


def get_system_message(g: Game, i: int) -> bytes:
    """``GetSystemMessage(i)``: system string *i*, expanded."""
    return parse_message_one_line(g, g.mem.cstr(g.sysmes(i)))


# ------------------------------------------------------------------ the user member ---
def get_user_member_string(g: Game, k: int) -> bytes:
    """``GetUserMemberString(k)``: field *k* of the member ``SetUserMember`` set (+0x4e040)."""
    m, gc = g.mem, g.gc
    p = m.u64(gc + GC_MEMBER)
    if p == 0 or not 0 <= k <= 0x23:
        return b''
    jobs = g.ptr(GC_JOBS)

    def jflag(j):
        return m.u8(jobs + _s32(j) * 0x98 + 0x91) & 1

    def jlv(j):
        return m.s8(p + _s32(j) + 0xc4)

    def jmax(j):
        return m.s8(p + _s32(j) + 0xd8)

    def num(v):
        return g.sprintf(b'%d', [_s32(v)])
    if k == 0:
        return m.cstr(p)
    if k == 1:
        return m.cstr(m.u64(jobs + m.u8(p + 0x34) * 0x98))
    if k == 2:
        return num(m.s8(p + 0x114) + 1)
    if k in (3, 10):
        j = m.u8(p + 0x34) if k == 3 else m.s32(gc + GC_INTS)
        if not jflag(j):
            if j != 1 or not m.u8(p + 0xbc) & 1 or m.s8(p + 0xc5) < MAX_JOB_LEVEL:
                return DASH2
        elif jlv(j) < MAX_JOB_LEVEL:
            return num(jlv(j))
        return m.cstr(g.sysmes(0x69))
    if k in (8, 0xb):
        j = m.u8(p + 0x34) if k == 8 else m.s32(gc + GC_INTS)
        if jflag(j) and jlv(j) < MAX_JOB_LEVEL and jlv(j) < jmax(j):
            return num(m.s16(p + _s32(j * 2) + 0xec))
        return DASH4
    if k in (9, 0xc):
        j = m.u8(p + 0x34) if k == 9 else m.s32(gc + GC_INTS)
        if jflag(j) and jlv(j) < MAX_JOB_LEVEL and jlv(j) < jmax(j):
            return num(m.s16(jobs + _s32(j) * 0x98 + jlv(j) * 2 + 0x2c))
        return DASH4
    if k in (0xd, 0xe):
        j = m.u8(p + 0x34) if k == 0xd else m.s32(gc + GC_INTS)
        if jflag(j) and jlv(j) < MAX_JOB_LEVEL and jlv(j) < jmax(j):
            return g.sprintf(b'%4d%s%4d', [m.s16(p + _s32(j * 2) + 0xec), m.cstr(g.sysmes(3)),
                                            m.s16(jobs + _s32(j) * 0x98 + jlv(j) * 2 + 0x2c)])
        d = m.cstr(g.sysmes(0xc))
        return g.sprintf(b'%s%s%s', [d, m.cstr(g.sysmes(3)), d])
    if k in (0x11, 0x12):
        j = m.u8(p + 0x34) if k == 0x11 else m.s32(gc + GC_INTS)
        if jflag(j):
            return g.sprintf(b'%2d/%2d', [jlv(j), MAX_JOB_LEVEL])
        return DASH4
    if k in (0x21, 0x22):
        j = m.u8(p + 0x34) if k == 0x21 else m.s32(gc + GC_INTS)
        if jflag(j):
            return num(jmax(j))
        return DASH2
    if k == 0x23:
        j = m.u8(p + 0x34)
        if jflag(j) and jlv(j) < MAX_JOB_LEVEL and jlv(j) < jmax(j):
            return num(m.s16(jobs + j * 0x98 + jlv(j) * 2 + 0x2c) - m.s16(p + j * 2 + 0xec))
        return DASH4
    if k == 4:
        return num(m.s32(p + 0x118))
    if k == 5:
        return num(m.s32(p + 0x1f0))
    if k == 6:
        return num(m.s32(p + 0x11c))
    if k == 7:
        return num(m.s32(p + 0x1f4))
    if k == 0xf:
        return num(m.s32(p + 0x38))
    if k == 0x10:
        lv = m.s8(p + 0x114)
        if lv > 0x61:
            return m.cstr(g.sysmes(0x77))
        return num(g.get_lv_param(lv + 1, 3) - m.s32(p + 0x38))
    if k == 0x1a:
        v = m.s32(p + 0x1f8)
        if v > 99:
            v = ((v - 100) & 0xFFFFFFFF) >> 1
            v = _s32(v + 100)
        lv1 = (m.s8(p + 0x114) + 1) & 0xFFFFFFFF
        q = _s32(lv1 + ((lv1 & 0xc000) >> 0xe)) >> 2
        return num(m.s32(p + 0x20c) + q + v + 3)
    if k == 0x20:
        return num(m.s32(p + 0xc0))
    return num(m.s32(p + (k - 0x13) * 4 + 0x1f0))


# ------------------------------------------------------------------ split by width ---
def _utf8(s: bytes, i: int):
    from .font import utf8_char, utf8_size
    z = s + b'\0'
    return utf8_char(z, i), utf8_size(z, i)


def _hang(what: str):
    raise RuntimeError(f'{what}: a character wider than the split width never advances (endless loop)')


def token_count(g: Game, s: bytes) -> int:
    """``GetTokenCount(gc, s)``: how many pieces ``SplitString`` cuts *s* into — at a tab or
    newline (skipped) or before the character that would pass the width at +0x17584."""
    width = g.mem.s32(g.gc + GC_WIDTH)
    if not s:
        return 0
    n = 0
    p = 0
    while True:
        k = 0
        while p + k < len(s):
            ch, size = _utf8(s[p:], k)
            if (ch - 9) & 0xFFFFFFFF < 2:
                k += 1
                break
            take = size + k
            if g.string_width(s[p:p + take]) > width:
                break
            k = take
        if k == 0:
            _hang('GetTokenCount')
        p += k
        n += 1
        if p >= len(s):
            return n


def split_string(g: Game, s: bytes) -> List[bytes]:
    """``SplitString(s, delim, &n)`` (the delimiter is unused): the pieces, cut where
    ``GetTokenCount`` cuts; each goes through a 0x80-byte stack buffer."""
    width = g.mem.s32(g.gc + GC_WIDTH)
    token_count(g, s)
    out = []
    p = 0
    while p < len(s):
        k = 0
        while True:
            ch, size = _utf8(s[p:], k)
            if (ch - 9) & 0xFFFFFFFF < 2:
                piece, step = k, k + 1
                break
            take = size + k
            if g.string_width(s[p:p + take]) > width:
                piece, step = k, k
                break
            k = take
            if p + k >= len(s):
                piece, step = k, k
                break
        if piece >= 0x80:
            raise RuntimeError('SplitString: a piece of 0x80 bytes or more overruns the stack buffer')
        out.append(s[p:p + piece])
        if step == 0:
            _hang('SplitString')
        p += step
    return out


def token_remove_string(g: Game, s: bytes) -> bytes:
    """``GetTokenRemoveString(s, delim)``: the pieces of ``SplitString`` concatenated."""
    acc = b''
    for piece in split_string(g, s):
        acc = g.sprintf(b'%s%s', [acc, piece])
    return acc


def token_change_string(s: bytes, frm: int, to: int) -> bytes:
    """``GetTokenChangeString(s, a, b)`` (``replace``): every single-byte *a* → *b*, in place;
    a byte 0x81..0x9F or 0xE0..0xFC (a Shift-JIS lead) skips the byte after it."""
    b = bytearray(s)
    i = 0
    frm &= 0xff
    while i < len(b):
        c = b[i]
        if (c + 0x7f) & 0xff < 0x1f:
            i += 2
            continue
        if (c + 0x20) & 0xff <= 0x1c:
            i += 2
            continue
        if c == frm:
            b[i] = to & 0xff
        i += 1
    return bytes(b)


__all__ = ['TAGS', 'Game', 'VsprintfAbort', 'atoi', 'regular_to_type', 'tag_end', 'get_regular_name',
           'parse_regular', 'parse_words', 'parse_message_one_line', 'parse_line', 'parse_message',
           'get_system_message', 'get_user_member_string', 'token_count', 'split_string',
           'token_remove_string', 'token_change_string']
