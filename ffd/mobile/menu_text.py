"""FFL Mobile's menu screens — ``class_5.method_135`` (``o.a(Graphics)``) and the layout engine
of ``class_20`` (``j``) they draw through, as the DoJa calls they make.

Reference model, verified on the jar under the JVM oracle (``tools/mobile_menu_oracle.py``;
``docs/formats/menu_text.md`` §11).  The Mobile menus are the Android ones' ancestor: one
table of 12-byte layout records (``j.field_1041``, ``layout.dat``'s Mobile twin) drawn by
``method_957`` / ``958`` (one record) / ``959`` (a range), positions read back with ``method_960``,
the record's data from the *user registers* ``field_1076`` (ints), ``field_1077`` (strings),
``field_1078`` (the member) and ``field_1079`` (sprites) — Android's ``SetUserValue`` &c.

Record (``2 + 12·i`` after the BE s16 count): ``kind u8, v5 s16, x u8, y s16, v6 u8, v7 u8,
v8 u8, v9 s16, flags u8`` (``flags & 63`` the string alignment, ``& 64`` multi-line, ``& 128``
the clock's colon always on).  Kinds: 0 nothing, 1 system string ``v5``, 2 image ``v5`` (source
``v6, v7``, size ``v8 × v9``), 3 window ``v8 × v9``, 4 user string, 5 a member field (35
selectors: name, job, level, job level …), 6 user sprite, 7 clock (``field_1076[v5]`` seconds),
8 user int, 9 the cursor / arrows / blinking triangles, 10 status icons (a bit mask), 11 an item
(icon + name), 12 ``class_5.field_120`` / ``121`` stat, 13 one of four fixed icons.

The screen (``class_5.field_93``): 0 main, 1 jobs, 2 abilities, 3 items, 4 magic, 5 equip,
6 status, 7 order, 8 config, 9 main (no cursor), 11 help, 13 shop, 14 party select / status,
15 name entry.  A screen draws its still parts into off-screen buffer 1 once (``field_136``),
then copies the buffer and draws the moving parts on the target.

State is a *world* (the tables: system strings, layout, jobs, items, magic, abilities,
commands, members — :func:`synth_world`, deterministic from a seed) and a *case* (the menu's
statics, the registers, the lists, the sprites).  Records are dicts keyed by the decompile's
field numbers; a field the model was not given raises :class:`Unsynth` (a generator gap, never
a Java error).
"""

from __future__ import annotations

import random
from typing import Dict, List, Optional, Sequence

from ffd.mobile import display as DP
from ffd.mobile import text as MT
from ffd.mobile import text_layout as TL
from ffd.mobile.draw_queue import Recorder, set_color_of
from ffd.mobile.field_screen import JavaArithmetic, JavaNull

SCHEMA = "fforacle.mobile.menu/1"

#: ``class_20.field_873``: item kind → icon column + 1 (a code literal)
ICON_MAP = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 26, 0)
#: ``class_5.field_89``: the equip screen's sort-message ids (a code literal; Android's
#: ``EQUIP_SORT_MESSAGES``)
SORT_MESSAGES = (64, 65, 69, 64, 65, 69, 67, 68, 69, 67, 68, 69, 67, 68, 69)
#: method_117's title per shop state
SHOP_TITLES = (189, 190, 191, 196, 197, 197, 192, 193, 197)

BLACK, WHITE, GREY, YELLOW = -16777216, -1, -8355712, -256
BUF = "buf1"                    # class_0.field_7[1]: the screens' still parts


class Unsynth(Exception):
    """The code read a record field the vector's world / case does not define."""


class Rec(dict):
    def __missing__(self, k):
        raise Unsynth(f"field {k}")


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


_jdiv, _jrem = TL._jdiv, TL._jrem


def _shl(a: int, n: int) -> int:
    return _s32(a << (n & 31))


def _sar(a: int, n: int) -> int:
    return _s32(a) >> (n & 31)


def _ix(a, i: int):
    """``a[i]`` with Java's bounds (``ArrayIndexOutOfBounds`` = ``IndexError``); ``a`` null → NPE."""
    if a is None:
        raise JavaNull("array")
    if i < 0 or i >= len(a):
        raise IndexError(i)
    return a[i]


def _put(a, i: int, v) -> None:
    if a is None:
        raise JavaNull("array")
    if i < 0 or i >= len(a):
        raise IndexError(i)
    a[i] = v


def _nn(o):
    if o is None:
        raise JavaNull("object")
    return o


def _s16(b: bytes, p: int) -> int:
    """``method_1036``: BE s16 (``ArrayIndexOutOfBounds`` past the end)."""
    if p < 0 or p + 1 >= len(b):
        raise IndexError(p)
    v = b[p] << 8 | b[p + 1]
    return v - 0x10000 if v & 0x8000 else v


def _s32be(b: bytes, p: int) -> int:
    """``method_1037``: BE s32."""
    if p < 0 or p + 3 >= len(b):
        raise IndexError(p)
    return _s32(int.from_bytes(b[p:p + 4], "big"))


def _u8(b: bytes, p: int) -> int:
    if p < 0 or p >= len(b):
        raise IndexError(p)
    return b[p]


def _pad(s: str, n: int) -> str:                  # method_969
    while len(s) < n:
        s = " " + s
    return s


def _jstr(v) -> str:
    """Java ``"" + v``."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def dense(v):
    """A case value: ``{"n": size, "v": {index: value}}`` is a sparse int array."""
    if isinstance(v, dict) and "n" in v and "v" in v:
        out = [v.get("z", 0)] * v["n"]
        for k, x in v["v"].items():
            out[int(k)] = x
        return out
    if isinstance(v, list):
        return [dense(x) for x in v]
    return v


def sparse(a: Sequence[int], zero: int = 0) -> dict:
    return {"n": len(a), "z": zero, "v": {str(i): x for i, x in enumerate(a) if x != zero}}


def pic_fields(p: dict) -> dict:
    """A vector's sprite (``{field: value}`` without the fields at a fresh ``class_18``'s
    values; 866, the animation, in hex) as every decompile field."""
    from ffd.mobile.effects import Picture
    out = DP.picture_fields(Picture())
    out[866] = None
    for k, v in p.items():
        k = int(k)
        out[k] = bytes.fromhex(v) if k == 866 and isinstance(v, str) else v
    return out


def pic_compact(fields: dict) -> dict:
    from ffd.mobile.effects import Picture
    base = DP.picture_fields(Picture())
    base[866] = None
    out = {}
    for k, v in fields.items():
        if k == 866 and v is not None:
            out["866"] = bytes(v).hex()
        elif base.get(k, object()) != v:
            out[str(k)] = v
    return out


# ------------------------------------------------------------------ the model ---
class MenuModel:
    """One ``method_135`` call on a world + case (see the module docstring)."""

    def __init__(self, world: dict, case: dict, rec: Optional[Recorder] = None):
        self.rec = rec or Recorder()
        self.sys: List[str] = list(world["sys"])
        for k, v in case.get("sys", {}).items():
            self.sys[int(k)] = v
        self.lay: bytes = bytes(world["layout"])
        self.jobs = [Rec(r) for r in world["jobs"]]
        self.items = [Rec(r) for r in world["items"]]
        self.magic = [Rec(r) for r in world["magic"]]
        self.abil = [Rec(r) for r in world["abil"]]
        self.cmds = [Rec(r) for r in world["cmds"]]
        self.sp16 = [Rec(r) for r in world["sp16"]]
        self.members = [Rec(r) for r in world["members"]]
        self.exp = bytes(world["exp"])
        self.f286 = list(world["f286"])
        self.O = Rec({int(k): dense(v) for k, v in case["o"].items()})     # class_5 statics
        self.J = Rec({int(k): dense(v) for k, v in case["j"].items()})     # class_20 statics
        self.X = dict(case.get("x", {}))                            # class_10 state / queries
        self.pics = [None if p is None else DP.picture_of(pic_fields(p))
                     for p in case["pics"]]                         # class_5.field_143
        self.slots = set(case.get("slots", (0,)))                   # field_1033 entries present
        self.n_img = case.get("n_img", 1)
        self.u_int = list(case["u_int"])                            # class_20.field_1076
        self.u_str = list(case["u_str"])                            # field_1077
        um = case.get("u_mem")
        self.u_mem = None if um is None else self.members[um]       # field_1078
        self.u_pic = [None] * 16                                    # field_1079
        self.fmt_i = list(case["fmt_i"])                            # field_1143
        self.fmt_s = list(case["fmt_s"])                            # field_1144
        self.g = case.get("g0", "target")                           # field_1032
        self.raw_level = False                                      # field j.a:Z
        self.target = "target"

    # ----------------------------------------------------------- lookups ---
    def m894(self, k):                       # party slot k → member index (-1 empty)
        return _ix(_ix(self.J[998], self.J[997]), k)

    def m929(self, k):
        if 0 <= k < 5:
            i = self.m894(k)
            return None if i == -1 else _ix(self.members, i)
        return None

    def m992(self):
        return sum(1 for k in range(5) if self.m894(k) != -1)

    def m935(self, i):                       # item or null
        return self.items[i] if 0 <= i < 640 else None

    def m946(self, i):                       # ability or null
        return _ix(self.abil, i) if 0 <= i < self.J[1019] else None

    def m949(self, i):
        for k in range(self.J[1038]):
            r = _ix(self.sp16, k)
            if r[439] == i:
                return r
        return None

    def m871(self, v):
        w = _ix(self.J[921], _jdiv(v - 1, 32))
        return (w & _shl(1, _jrem(v - 1, 32))) != 0

    def m881(self, k):
        return (_ix(self.J[921], _jdiv(k, 32)) & _shl(1, _jrem(k, 32))) != 0

    def m993(self, k):
        if 0 <= k < 20:
            return (_ix(self.J[1002], k // 8) >> (k % 8) & 1) != 0
        return False

    def m996(self, i):
        if i >= 256:
            return False
        b = _ix(_ix(self.J[1000], self.J[1006]), _jdiv(i, 8))
        return (_sar(b, _jrem(i, 8)) & 1) != 0

    def m891(self):                          # money
        return _ix(self.J[999], self.J[1006])

    def m906(self, k):
        return _ix(self.J[1049], k)

    def m919(self, m):
        return _s32(_ix(m[212], 7) + _jdiv(m[200] + 1, 4) + _ix(m[212], 2) + 3)

    def m931(self, i, k):
        p = 2 + i * 9
        if k == 0:
            return _s16(self.exp, p)
        if k == 1:
            return _s16(self.exp, p + 2)
        if k == 2:
            return _u8(self.exp, p + 4)
        if k == 3:
            return _s32be(self.exp, p + 5)
        return 0

    def m91(self, m, job):                   # class_5.method_91: job mastered (level ≥ 20)
        if (_ix(self.jobs, job)[255] & 1) == 0:
            return False
        return _ix(m[197], job) >= 20

    def m151(self, k):                       # main-menu command k enabled
        if (self.O[96] & _shl(1, k)) == 0:
            return False
        if 1 <= k <= 9:
            return True
        if k == 10:
            return bool(self.X["m416"])
        return False

    def m158(self, k, mi):
        m = _ix(self.members, mi)
        if k in (0, 1):
            v = _ix(m[181], k)
            if v != 0:
                it = _ix(self.items, v)
                if it[269] & 1:
                    return True
                if (m[206] & 2) and (it[269] & 2):
                    return True
        return False

    def m159(self, k, mi):
        m = _ix(self.members, mi)
        if m[182] & _shl(1, k):
            return False
        if k in (0, 1):
            v = _ix(m[181], 1 if k == 0 else 0)
            if v != 0:
                it = _ix(self.items, v)
                if it[269] & 1:
                    return False
                if (m[206] & 2) and (it[269] & 2):
                    return False
        return True

    def m97(self, i):
        return _ix(_nn(self.m935(i))[275], 0)

    # ------------------------------------------------------- text / tags ---
    def _tag(self, name, n):                 # method_1047
        if name == "cha":
            return _nn(_ix(self.members, n))[171]
        if name == "par":
            return _ix(self.members, self.m894(n))[171]
        if name == "ite":
            return _nn(self.m935(n))[256]
        if name == "job":
            return _ix(self.jobs, n)[241]
        if name == "abc":
            return _ix(self.cmds, n)[500]
        if name == "abp":
            return _ix(self.abil, n)[34]
        if name == "mag":
            return _ix(self.magic, n)[148]
        if name == "usv":
            return _jstr(_ix(self.u_int, n))
        if name == "usm":
            return _jstr(_ix(self.u_str, n))
        raise Unsynth(f"tag {name}")

    def m950(self, k):                       # a system string, tags expanded
        return MT.expand(_ix(self.sys, k), self._tag)

    def fmt1(self, f, v):                    # method_1146
        self.fmt_i[0] = v
        return TL.jformat(f, self.fmt_i, self.fmt_s)

    def fmt2(self, f, a, b):                 # method_1147
        self.fmt_s[0], self.fmt_s[1] = a, b
        return TL.jformat(f, self.fmt_i, self.fmt_s)

    # ----------------------------------------------------------- drawing ---
    def color(self, c):                      # method_975
        self.rec.add(self.g, "setColor", set_color_of(c))

    def fill(self, x, y, w, h):              # method_977
        self.rec.add(self.g, "fillRect", x, y, w, h)

    def line(self, x0, y0, x1, y1):          # method_976
        self.rec.add(self.g, "drawLine", x0, y0, x1, y1)

    def img(self, x, y, sx, sy, w, h):       # method_984(field_1033[0], …)
        self.rec.draw_image(self.g, "slot0", x, y, sx, sy, w, h)

    def img985(self, g, slot, x, y, sx, sy, w, h, flip, alpha):   # method_985
        name = f"slot{slot}"
        self.rec.add(g, "setFlipMode", flip)
        if alpha < 255:
            self.rec.set_alpha(name, alpha)
        self.rec.draw_image(g, name, x, y, sx, sy, w, h)
        if alpha < 255:
            self.rec.set_alpha(name, 255)
        self.rec.add(g, "setFlipMode", 0)

    def buffer(self):                        # method_982(method_1063(1))
        self.rec.add(self.g, "setFlipMode", 0)
        self.rec.draw_image(self.g, BUF, 0, 0)
        self.rec.add(self.g, "setFlipMode", 0)

    def _draw_s(self, g, s, x, y, fl):       # method_987
        if s is None:
            if fl & 6:
                raise JavaNull("string width")
            self.rec.add(g, "drawString", None, _s32(x), _s32(y + TL.FONT.ascent - (
                TL.FONT.height >> 1 if fl & 16 else TL.FONT.height if fl & 32 else 0)))
            return
        TL.draw_string(self.rec, g, s, _s32(x), _s32(y), fl)

    def _draw_l(self, g, s, x, y, fl):       # method_988
        _nn(s)
        TL.draw_string_lines(self.rec, g, s, _s32(x), _s32(y), fl, width=self.J.get(896, 240))

    def text(self, s, x, y, fl):             # method_978
        self._draw_s(self.g, s, x, y, fl)

    def lines(self, s, x, y, fl):            # method_979
        self._draw_l(self.g, s, x, y, fl)

    def num(self, n, x, y):                  # method_980
        self._draw_s(self.g, _jstr(n), x, y, 12)

    def window(self, x, y, w, h):            # method_990
        TL.draw_window(self.rec, self.g, x, y, w, h)

    def pic(self, p, g=None):                # class_18.method_841
        DP.picture_calls(p, self.rec, g or self.g, exists=lambda s: s in self.slots)

    def cursor(self, x, y, alpha, blink=False):   # method_964
        d = (0 if self.J[883] & 8 else 2) if blink else 0
        self.img985(self.g, 0, _s32(x + d), y, 8, 40, 16, 16, 0, alpha)

    def c965(self, x, y, a):
        self.cursor(x, y, a)

    def c966(self, x, y):
        self.cursor(x, y, 255, True)

    def c967(self, x, y):
        self.cursor(x, y, 255)

    # ------------------------------------------------------ layout engine ---
    def P(self, i, k):                       # method_960
        p = i * 12 + 2
        if 0 <= i < _s16(self.lay, 0):
            if k == 0:
                return _u8(self.lay, p)
            if k == 1:
                return _s16(self.lay, p + 1)
            if k == 2:
                return _u8(self.lay, p + 3)
            if k == 3:
                return _s16(self.lay, p + 4)
            if k == 4:
                return _u8(self.lay, p + 6)
            if k == 5:
                return _u8(self.lay, p + 7)
            if k == 6:
                return _u8(self.lay, p + 8)
            if k == 7:
                return _s16(self.lay, p + 9)
            if k == 8:
                return _u8(self.lay, p + 11)
            return -1
        return -1

    def P4(self, i):                         # class_5.method_134: x, y, w, h
        return [self.P(i, 2), self.P(i, 3), self.P(i, 6), self.P(i, 7)]

    def R(self, i, dx=0, dy=0):              # method_958
        self.record(self.g, i, dx, dy)

    def L(self, a, b, dx=0, dy=0):           # method_959
        while a <= b:
            self.record(self.g, a, dx, dy)
            a += 1

    def _member_field(self, m, v5):          # method_957 kind 5
        jobs = self.jobs
        if v5 == 0:
            return m[171]
        if v5 == 1:
            return _ix(jobs, m[176])[241]
        if v5 == 2:
            return _jstr(_s32(m[200] + 1))
        if v5 in (3, 10):
            j = m[176] if v5 == 3 else _ix(self.u_int, 0)
            if (_ix(jobs, j)[255] & 1) == 0:
                return "--"
            if _ix(m[197], j) >= 20 and not self.raw_level:
                return _ix(self.sys, 105)
            return _jstr(_ix(m[197], j))
        if v5 == 4:
            return _jstr(m[201])
        if v5 == 5:
            return _jstr(_ix(m[212], 0))
        if v5 == 6:
            return _jstr(m[202])
        if v5 == 7:
            return _jstr(_ix(m[212], 1))
        if v5 in (8, 11, 9, 12):
            j = m[176] if v5 in (8, 9) else _ix(self.u_int, 0)
            if (_ix(jobs, j)[255] & 1) == 0:
                return "----"
            lv = _ix(m[197], j)
            if lv + 1 >= self.J[985] or lv + 1 >= _ix(m[198], j):
                return "----"
            if v5 in (8, 11):
                return _jstr(_ix(m[199], j))
            return _jstr(_ix(_ix(jobs, j)[251], lv))
        if v5 in (13, 14):
            j = m[176] if v5 == 13 else _ix(self.u_int, 0)
            dash = _ix(self.sys, 12) + _ix(self.sys, 3) + _ix(self.sys, 12)
            if _ix(jobs, j)[255] & 1:
                lv = _ix(m[197], j)
                if lv < 20 and lv < self.J[985] and lv < _ix(m[198], j):
                    return (_pad(_jstr(_ix(m[199], j)), 4) + _ix(self.sys, 3)
                            + _pad(_jstr(_ix(_ix(jobs, j)[251], lv)), 4))
                return dash
            return dash
        if v5 == 15:
            return _jstr(m[177])
        if v5 == 16:
            if m[200] >= 99 or m[200] + 1 >= self.J[984]:
                return _ix(self.sys, 119)
            return _jstr(_s32(self.m931(m[200] + 1, 3) - m[177]))
        if v5 in (17, 18):
            j = m[176] if v5 == 17 else _ix(self.u_int, 0)
            if _ix(jobs, j)[255] & 1:
                return _pad(_jstr(_ix(m[197], j)), 2) + "/" + _pad(_jstr(self.J[985]), 2)
            return "----"
        if 19 <= v5 <= 31 and v5 != 26:
            return _jstr(_ix(m[212], v5 - 19))
        if v5 == 26:
            return _jstr(self.m919(m))
        if v5 == 32:
            return _jstr(m[196])
        if v5 in (33, 34):
            j = m[176] if v5 == 33 else _ix(self.u_int, 0)
            if (_ix(jobs, j)[255] & 1) == 0:
                return "----"
            return _jstr(_ix(m[198], j))
        return ""

    def record(self, g, i, x, y):            # method_957(g, i, x, y)
        L = self.lay
        p = i * 12 + 2
        if not (0 <= i < _s16(L, 0)):
            return
        kind = _u8(L, p)
        v5 = _s16(L, p + 1)
        x = _s32(_u8(L, p + 3) + x)
        y = _s32(_s16(L, p + 4) + y)
        v6, v7, v8 = _u8(L, p + 6), _u8(L, p + 7), _u8(L, p + 8)
        v9 = _s16(L, p + 9)
        v36 = _u8(L, p + 11)
        many = (v36 & 64) != 0
        fl = v36 & 63
        out = self._draw_l if many else self._draw_s
        if kind == 1:
            out(g, _ix(self.sys, v5), x, y, fl)
        elif kind == 2:
            if not 0 <= v5 < self.n_img:
                raise IndexError(v5)
            if v5 in self.slots:
                self.img985(g, v5, x, y, v6, v7, v8, v9, 0, 255)
            else:
                self._null_img(g, x, y, v6, v7, v8, v9)
        elif kind == 3:
            TL.draw_window(self.rec, g, x, y, v8, v9)
        elif kind == 4:
            s = _ix(self.u_str, v5)
            if s is not None:
                out(g, s, x, y, fl)
        elif kind == 5:
            s = "" if self.u_mem is None else self._member_field(self.u_mem, v5)
            out(g, s, x, y, fl)
        elif kind == 6:
            p_ = _ix(self.u_pic, v5)
            if p_ is not None:
                p_.x, p_.y = x, y
                self.pic(p_, g)
        elif kind == 7:
            t = _ix(self.u_int, v5)
            always = (v36 & 128) == 0
            hh, mm = _jdiv(t, 3600), _jrem(_jdiv(t, 60), 60)
            self._draw_s(g, _jstr(hh), x + 12, y, 12)
            if (self.J[883] & 15) > 3 or always:
                self._draw_s(g, _ix(self.sys, 4), x + 12, y, 9)
            self._draw_s(g, ("0" + _jstr(mm)) if mm < 10 else _jstr(mm), x + 18, y, 9)
        elif kind == 8:
            self._draw_s(g, _jstr(_ix(self.u_int, v5)), x, y, fl)
        elif kind == 9:
            b = self.J[883] >> 3 & 1
            if v5 == 0:
                self.img985(g, 0, x, y, 8, 40, 16, 16, 0, 255)
            elif v5 in (1, 2):
                self.img985(g, 0, x, y, 64 + ((v5 - 1) << 3) + (b << 4), 0, 8, 8, 0, 255)
            elif v5 in (3, 4):
                self.img985(g, 0, x, y, 152 + (v5 - 3) * 6 + b * 12, 0, 6, 8, 0, 255)
        elif kind == 10:
            bits = _ix(self.u_int, v5)
            for k in range(22):
                if bits & (1 << k):
                    self.img985(g, 0, x, y, k << 3, 8, 8, 8, 0, 255)
                    x = _s32(x + 8)
        elif kind == 11:
            v1 = _ix(self.u_int, v5)
            if v1 > 0:
                it = _nn(self.m935(v1))
                ic = _ix(ICON_MAP, it[258])
                if ic != 0:
                    self.img985(g, 0, x, y + 2, (ic - 1) << 3, 8, 8, 8, 0, 255)
                self._draw_s(g, it[256], x + 10, y, 9)
        elif kind == 12:
            arr = self.O[120] if v5 < 13 else self.O[121]
            out(g, _jstr(_ix(arr, _jrem(v5, 13))), x, y, fl)
        elif kind == 13:
            t = (136, 48, 29, 8, 168, 48, 23, 8, 128, 0, 8, 8, 160, 40, 29, 8)
            k = v5 << 2
            self.img985(g, 0, x, y, _ix(t, k), _ix(t, k + 1), _ix(t, k + 2), _ix(t, k + 3), 0, 255)

    def _null_img(self, g, x, y, sx, sy, w, h):
        self.rec.add(g, "setFlipMode", 0)
        self.rec.add(g, "drawImage", None, 255, x, y, sx, sy, w, h)   # the stand-in draws nothing
        self.rec.add(g, "setFlipMode", 0)

    # ------------------------------------------------------ member panels ---
    def _hp_colour(self, m):
        if m[201] == 0:
            return -65536
        if m[201] <= _jdiv(_ix(m[212], 0), 8):
            return -891614
        return -1

    def _pose(self, m, p):                   # the sprite's pose by HP / status
        if m[201] != 0 and (m[203] & 128) == 0:
            p.play(3 if m[201] <= _jdiv(_ix(m[212], 0), 8) else 0)
        else:
            p.play(9)

    def m1084(self, m, p, y, mode):          # main menu panel
        if m is None:
            return
        self.u_mem = m
        self.color(-1)
        self.L(31, 34, 0, y)
        if mode == 0:
            for k in range(35, 43):
                self.color(self._hp_colour(m) if k == 36 else -1)
                self.R(k, 0, y)
        elif mode == 1:
            for k in range(43, 47):
                self.color((YELLOW if self.m91(m, m[176]) else -1) if k == 44 else -1)
                self.R(k, 0, y)
        if p is not None:
            self._pose(m, p)
            self.u_pic[0] = p
            self.R(47, _shl(m[208], 4), y)
        for k in range(1, 16):
            if m[203] & (1 << (k - 1)):
                self.R(k, 0, y)

    def m1085(self, m, p, y):                # sub-screen member panel
        if m is None:
            return
        self.u_mem = m
        self.color(-1)
        self.L(48, 51, 0, y)
        for k in range(52, 60):
            self.color(self._hp_colour(m) if k == 53 else -1)
            self.R(k, 0, y)
        if p is not None:
            self._pose(m, p)
            self.u_pic[0] = p
            self.R(60, 0, y)
        for k in range(16, 31):
            if m[203] & (1 << (k - 16)):
                self.R(k, 0, y)

    # --------------------------------------------------------- lists ---
    def m877(self, x, y, top, h, cur):       # an item list (equip)
        J = self.J
        n = _jdiv(h - 6 - 6 + 2, 14)
        k = 0
        while k < n and J[918] + k < J[915]:
            i = J[918] + k
            if self.m881(i):
                sy, col = 8, -1
            else:
                sy, col = 16, GREY
            self.color(col)
            v10 = _ix(J[919], i)
            if v10 == 0:
                s = "" if J[914] == 4 else _ix(self.sys, 113)
            else:
                it = _ix(self.items, v10)
                s, cnt = it[256], _ix(J[1009], v10)
                ic = _ix(ICON_MAP, it[258])
                if ic != 0:
                    self.img(x - 10, y + 2 + k * 14, (ic - 1) << 3, sy, 8, 8)
                self.num(cnt, x + 108, y + k * 14)
            self.text(s, x, y + k * 14, 9)
            k += 1
        if cur:
            self.c967(x - 16, y - 2 + J[917] * 14)
            a = 64 + ((J[883] >> 3 & 1) << 4)
            if J[918] > 0:
                self.img(62, top, a, 0, 8, 6)
            if J[918] < J[915] - n:
                self.img(62, top + h - 6, a + 8, 0, 8, 6)

    def m879(self, y, h):                    # the shop's sell list
        J = self.J
        cnt, s = 0, ""
        n = _jdiv(h - 6 - 6 + 2 + 4, 16) << 1
        k = 0
        while k < n and J[918] + k < J[915]:
            i = J[918] + k
            x = 4 + k % 2 * 116
            if self.m881(i):
                sy, col = 8, -1
            else:
                sy, col = 16, GREY
            if J[914] in (4, 5):
                v = _ix(J[919], i)
                if v == 0:
                    s = ""
                else:
                    s = _ix(self.items, v)[256]
                    cnt = _ix(J[1009], v)
            ic = _ix(J[920], i)
            if ic != 0:
                self.img(x, y + 8 + ((k // 2) << 4) + 4, (ic - 1) << 3, sy, 8, 8)
            self.color(col)
            self.text(s, x + 8, y + 6 + ((k // 2) << 4) + 4, 9)
            if cnt != -1:
                self.num(cnt, x + 8 + 108, y + 6 + ((k // 2) << 4) + 4)
            k += 1
        self.c967(_jrem(J[916], 2) * 116, y + 6 + (_jdiv(J[916], 2) << 4) + 4)
        a = 64 + ((J[883] >> 3 & 1) << 4)
        if J[918] > 0:
            self.img(116, y, a, 0, 8, 6)
        if J[918] < J[915] - n:
            self.img(116, y + h - 6, a + 8, 0, 8, 6)

    def m880(self, y0, y1, h, arrows):       # the magic list (abilities screen)
        J = self.J
        cols, x0, dx = 2, 10, 120
        if J[914] == 3:
            x0, dx, cols = 20, 72, 3
        rows = _jdiv(J[915], cols) + (1 if _jrem(J[915], cols) > 0 else 0)
        last = max(0, rows - 8)
        for k in range(cols << 3):
            i = J[918] * cols + k
            x = x0 + k % cols * dx
            y = y0 + k // cols * 18
            if i >= J[915]:
                break
            col = -1 if self.m881(i) else GREY
            if _ix(J[919], i) != 0:
                ic = _ix(J[920], i)
                if ic != 0:
                    self.img(x, y + 2, (ic - 1) << 3, 8 if self.m881(i) else 16, 8, 8)
                self.color(col)
                self.text(_ix(self.magic, _ix(J[919], i))[148], x + 8, y, 9)
            if i == J[916]:
                self.c967(x - (16 if J[914] == 3 else 8), y)
        if arrows:
            a = 64 + ((J[883] >> 3 & 1) << 4)
            if J[918] > 0:
                self.img(116, y1 + 5, a, 0, 8, 6)
            if J[918] < last:
                self.img(116, y1 + h - 11, a + 8, 0, 8, 6)

    # ----------------------------------------------------- class_5 parts ---
    def m137(self, a, x, y, col):            # an ability row
        self.color(col)
        if a is not None:
            if a[51] & 1:
                self.img(x, y + 1, 91, 40, 3, 10)
            if (a[47] & 2) == 0:
                self.img(x + 3, y + 2, _shl(a[36] - 1, 3), 32, 8, 8)
            self.text(a[34], x + 12, y, 9)
        else:
            self.text(_ix(self.sys, 9), x + 12, y, 9)

    def m138(self, m, x, y, sel):            # the ability windows; the selected row's y
        found, y2 = -1, y
        if m[229] > 0:
            h = (m[229] << 4) + 16
            self.window(x, y, 120, h)
            self.img(x + 8, y + 4, 96, 40, 62, 8)
            for k in range(m[229]):
                a = self.m946(_ix(m[230], k))
                ry = y + 12 + (k << 4) + 8 - 6
                self.m137(a, x + 7, ry, -13312)
                if k == sel:
                    found = ry
            y2 = y + h
        if m[231] > 0:
            h = m[231] * 24 + 16
            self.window(x, y2, 120, h)
            self.img(x + 8, y2 + 4, 96, 48, 40, 8)
            k = 0
            while k < m[231]:
                aid = _ix(m[232], k)
                ry = y2 + 12 + k * 24
                a, slots = None, 1
                if aid > 0:
                    a = _nn(self.m946(aid))
                    slots = a[36]
                hh = slots * 24
                self.color(_s32(255 << 24 | 136 << 16 | 136 << 8 | 224))
                self.line(x + 2, ry, x + 116, ry)
                self.m137(a, x + 7, ry + _jdiv(hh, 2) - 6, -1)
                ry = ry + _jdiv(hh, 2) - 6
                if k + m[229] == sel:
                    found = ry
                if aid > 0:
                    k += _nn(self.m946(aid))[36] - 1
                k += 1
        return found

    def m139(self, x, y, sel, every):        # the five panels + target cursor
        a = 64 + 128 * (self.O[95] & 1)
        for k in range(5):
            if self.m894(k) != -1:
                self.m1085(self.m929(k), _ix(self.pics, _ix(self.O[104], k)), 24 + k * 42)
        x += 2
        y += 22
        if every:
            for k in range(5):
                if self.m894(k) != -1:
                    self.c965(x, y + k * 42, a)
        else:
            self.c967(x, y + sel * 42)

    def m141(self, it):                      # who can use / equip the item
        _nn(it)
        n, mask = 0, 0
        for k in range(20):
            if self.m993(k) and (_ix(self.jobs, k)[255] & 2):
                n += 1
                mask |= 1 << k
        rows = _jdiv(n - 1, 3) + 1
        h = 42 + rows * 12 + (rows - 1) * 6
        y = _jdiv(308 - h, 2)
        self.color(_s32(128 << 24))
        self.fill(0, 0, 240, 320)
        self.window(0, y, 240, h)
        y += 10
        if 0 < it[258] <= 24:
            ic = _ix(ICON_MAP, it[258])
            if 0 < ic < 27:
                self.img(8, y + 2, 8 * (ic - 1), 8, 8, 8)
        self.color(-1)
        self.text(it[256], 16, y, 9)
        self.text(_ix(self.sys, 117), 136, y, 9)
        n = 0
        y += 22
        for k in range(20):
            x = 8 + n % 3 * 76
            if mask & (1 << k):
                job = _ix(self.jobs, k)
                self.color(-1)
                t = it[258]
                if t <= 0 or t > 23 or t == 15 or (job[246] & _shl(1, t - 1)) == 0 or (
                        it[276] != 0 and (it[276] & (1 << k)) == 0):
                    self.color(GREY)
                self.text(job[241], x, y, 9)
                n += 1
                if n > 0 and n % 3 == 0:
                    y += 18

    def m143(self, kind, i):
        if kind == 1:
            return _ix(self.cmds, i)[500]
        if kind == 2:
            return _ix(self.magic, i)[148]
        return ""

    def m142(self, i, x, y):                 # a spell's info box
        mg = _ix(self.magic, i)
        if i == 0:
            return
        self.color(-1)
        self.text(mg[148], x + 12, y + 6, 9)
        if 0 < mg[150] <= 3:
            s = self.fmt2("%sＬＶ%s", _ix(self.sys, 136 + mg[150] - 1), _ix(self.sys, 230 + mg[151]))
            self.text(s, x + 12, y + 22, 9)
        elif mg[150] == 16:
            r = self.m949(i)
            if r is not None:
                self.color(-1)
                s = self.m143(_ix(r[441], 0), _ix(r[441], 1))
                self.text(s, x + 60 - _jdiv(TL.string_width(s), 2), y + 22, 9)
                self.text(_ix(self.sys, 7), 120, y + 22, 10)
                s = self.m143(_ix(r[441], 2), _ix(r[441], 3))
                self.text(s, x + 180 - _jdiv(TL.string_width(s), 2), y + 22, 9)
        self.color(-1)
        a, b, on = "", "", False
        if mg[153] in (1, 2):
            on = True
            a = _ix(self.sys, 139 if mg[153] == 1 else 140)
            b = self.fmt1("%d", mg[154])
        if on:
            self.text(a, x + 160, y + 6, 9)
        self.text(b, x + 228, y + 6, 12)
        self.lines(mg[149], x + 12, y + 38, 9)

    def m148(self, k, x, y):                 # a sprite at (x + 8, y + 12)
        p = _nn(_ix(self.pics, k))
        p.x, p.y, p.prio = _s32(x + 8), _s32(y + 12), 8
        self.pic(p)

    def m149(self, y, x1, x2, on):           # the party's left / right arrows
        if not on and self.m992() > 1:
            on = True
        if on:
            b = 1 if (self.O[95] & 6) == 0 else 0
            self.img(x1 + 1, y + 2, 70, 40, 15, 10)
            self.img(x1, y + b, 40, 40, 15, 10)
            self.img(x2 + 1, y + 2, 70, 40, 15, 10)
            self.img(x2, y + b, 55, 40, 15, 10)

    def m150(self, n, digits, pad):          # class_5.method_150
        return TL.number_string(n, digits, pad, self.sys)

    def _begin(self):                        # the still parts: buffer 1 cleared
        self.g = BUF
        self.color(BLACK)
        self.fill(0, 0, 240, 320)

    def _blit(self, G):
        self.g = G
        self.buffer()

    # --------------------------------------------------------- screens ---
    def draw(self, G="target"):             # method_135
        s = self.O[93]
        if s == 0:
            self.m136(G, 0)
        elif s == 1:
            self.s1(G)
        elif s == 2:
            self.s2(G)
        elif s == 3:
            self.s3(G)
        elif s == 4:
            self.s4(G)
        elif s == 5:
            self.s5(G)
        elif s == 6:
            self.m144(G, self.m929(self.O[98]), self.O[98])
            self.g = G
            self.m149(48, 0, 224, False)
        elif s == 7:
            self.m136(G, 7)
        elif s == 8:
            self.m145(G)
        elif s == 9:
            self.m136(G, 9)
        elif s == 11:
            self.m107(G)
        elif s == 13:
            self.m117(G)
        elif s == 14:
            self.s14(G)
        elif s == 15:
            self.m147(G)

    def m136(self, G, mode):                 # main menu (0), order (7), main without cursor (9)
        O = self.O
        if O[136]:
            self._begin()
            self.L(67, 71)
            if mode == 7:
                self.color(-1)
                self.R(87)
                self.color(-13312)
                self.R(88)
            else:
                for k in range(10):
                    self.color(-1 if self.m151(k + 1) else GREY)
                    self.R(k + 77)
            self.color(-1)
            self.u_int[0] = self.m891()
            self.L(62, 64)
            self.color(-1)
            self.u_str[0] = self.X["f292"]
            self.R(61)
            O[136] = False
        self._blit(G)
        blink = 64 + 128 * (O[95] & 1)
        if mode == 0:
            x, y = self.P(77 + _ix(O[97], 0), 2), self.P(77 + _ix(O[97], 0), 3)
            self.c965(x - 18, y - 2, 255 if O[100] == 0 else blink)
        self.color(-1)
        self.u_int[0] = _s32(_tdiv(self.J[973], 1000))
        self.R(66)
        for k in range(5):
            if self.m894(k) != -1:
                p = None
                if mode != 7 or O[100] < 2 or (k != _ix(O[97], 1) and k != _ix(O[97], 2)):
                    p = _ix(self.pics, _ix(O[104], k))
                self.m1084(self.m929(k), p, k * 63, O[137])
        if mode == 0:
            if O[100] == 1:
                self.c967(1, 31 + 63 * O[98])
        elif mode == 7:
            if O[100] == 0:
                self.color(-13312)
                self.R(89)
            if O[100] >= 2:
                a, b = _ix(O[97], 1), _ix(O[97], 2)
                i8, i9 = self.m894(a), self.m894(b)
                p18, p1 = _ix(O[104], a), _ix(O[104], b)
                y2, y4 = 31 + 63 * a, 31 + 63 * b
                x6 = 16 if i8 != -1 and _ix(self.members, i8)[208] != 0 else 0
                x7 = 16 if i9 != -1 and _ix(self.members, i9)[208] != 0 else 0
                t = O[102]
                if O[100] == 2:
                    x6 = x6 + 17 + (18 - x6) * t
                    x7 = x7 + 17 - (14 - x7) * t
                elif O[100] == 3:
                    x6 = 35
                    y2 += _jdiv(_s32(_s32((b - a) * 63) * t), O[103])
                    x7 = 3
                    y4 += _jdiv(_s32(_s32((a - b) * 63) * t), O[103])
                elif O[100] == 4:
                    x6 = 35 - (18 - x6) * t
                    x7 = 3 + (14 - x7) * t
                    y2, y4 = y4, y2
                if i8 != -1:
                    self.m148(p18, x6, y2)
                if i9 != -1:
                    self.m148(p1, x7, y4)
            if _ix(O[97], 2) != -1:
                self.c965(5, 31 + 63 * _ix(O[97], 2), blink)
            self.c967(1, 31 + 63 * _ix(O[97], 1))

    def s1(self, G):                         # jobs
        O, J, jobs = self.O, self.J, self.jobs
        slot = O[98]
        m = self.m929(slot)
        blink = 64 + 128 * (O[95] & 1)
        if O[136]:
            self._begin()
            self.L(90, 94)
            self.u_mem = m
            self.color(-1)
            self.color(-1)
            self.L(97, 99)
            self.R(104)
            mm = _nn(m)
            if self.m91(mm, mm[176]):
                self.color(YELLOW)
                self.R(109)
            else:
                self.color(-1)
                self.L(105, 108)
            self.u_pic[0] = _ix(self.pics, _ix(O[104], slot))
            self.R(110)
            self.u_int[0] = _ix(jobs, mm[176])[246]
            self.R(111)
            if mm[191] & 1:
                self.color(-16717313)
                self.L(102, 103)
                self.color(-1)
            else:
                self.color(GREY)
            self.L(95, 96)
            if O[100] == 2:
                self.color(-1)
                if _ix(O[97], 3) == 0:
                    pick = _ix(O[122], _ix(O[97], 2))
                    self.u_str[0] = _ix(jobs, mm[176])[241]
                    self.R(121)
                    self.u_str[1] = _ix(jobs, pick)[241]
                    self.R(125)
                    if self.m91(mm, mm[176]):
                        self.color(YELLOW)
                        self.R(124)
                    else:
                        self.color(-1)
                        self.L(122, 123)
                    if self.m91(mm, pick):
                        self.color(YELLOW)
                        self.R(128)
                    else:
                        self.color(-1)
                        self.u_int[0] = pick
                        self.L(126, 127)
                    self.color(-1)
                    self.L(129, 135)
                    for k in range(7):
                        dy = self.P(k + 129, 3)
                        self.u_int[0] = _ix(O[120], k)
                        self.u_int[1] = _ix(O[121], k)
                        self.color(-1)
                        self.R(136, 0, dy)
                        d = 1
                        if O[120][k] < O[121][k]:
                            self.color(-11862198)
                            d = 0
                        elif O[120][k] > O[121][k]:
                            self.color(-114118)
                            d = 2
                        self.R(d + 137, 0, dy)
                        self.R(140, 0, dy)
            O[136] = False
        self._blit(G)
        f97 = O[97]
        x, y = self.P(95 + _ix(f97, 1), 2), self.P(95 + _ix(f97, 1), 3)
        self.c965(x - 18, y - 2, 255 if O[100] == 0 else blink)
        mm = _nn(m)
        job = _ix(O[122], _ix(f97, 2)) if mm[191] & 1 else mm[176]
        lv = _ix(mm[197], job) if _ix(jobs, job)[255] & 1 else 0
        self.color(-1)
        if O[100] == 0:
            self.u_str[0] = _ix(self.sys, 106 + f97[1])
            self.u_str[1] = _ix(self.sys, 108 + f97[1])
            self.L(113, 114)
        else:
            self.u_str[0] = _ix(jobs, job)[241]
            self.u_str[1] = _ix(jobs, job)[242]
            self.L(113, 114)
            self.u_int[0] = job
            if self.m91(mm, job):
                self.color(YELLOW)
                self.R(119)
            else:
                self.color(-1)
                self.L(115, 118)
            self.color(-1)
            self.R(112)
            self.u_int[0] = _ix(jobs, job)[246]
            self.R(120)
        if O[100] > 1 and O[100] != 10:
            if O[100] == 2:
                if _ix(jobs, job)[255] & 1:
                    self.L(143, 144)
                if _ix(f97, 3) == 0:
                    self.u_pic[0] = _ix(self.pics, 19)
                    self.u_pic[1] = _ix(self.pics, 5 + _ix(f97, 2))
                    self.L(141, 142)
                    return
                if f97[3] == 1:
                    top = J[985]
                    for k in range(8):
                        i = _ix(f97, 4) + k
                        if top <= i:
                            break
                        kind = _ix(_ix(jobs, job)[252], i)
                        aid = _ix(_ix(jobs, job)[253], i)
                        s = _ix(self.sys, 111)
                        if O[141] <= i:
                            s = _ix(self.sys, 104)
                        elif kind != 0:
                            if kind == 1:
                                s = _ix(self.abil, aid)[34]
                            elif kind == 2:
                                s = _ix(self.magic, aid)[148]
                            elif kind == 3 and aid == 1:
                                s = _ix(self.sys, 18)
                        dy = k << 4
                        self.u_int[0] = i + 1
                        self.u_str[0] = s
                        self.color(GREY if lv < i else -1)
                        self.L(146, 147, 0, dy)
                        self.R(148, 0, dy)
                        if lv <= i:
                            self.u_int[0] = _ix(mm[199], job) if lv == i else 0
                            self.u_int[1] = _ix(_ix(jobs, job)[251], i)
                            self.L(149, 151, 0, dy)
                        else:
                            self.color(YELLOW)
                            self.R(152, 0, dy)
                    if f97[4] > 0:
                        self.R(153)
                    if f97[4] < top - 8:
                        self.R(154)
        else:
            pos = (52, 126, 52, 170, 32, 214)
            self.m149(24, 0, 224, False)
            if (mm[191] & 1) == 0:
                self.color(-1)
                self.R(145)
                return
            for k in range(O[123]):
                if k < 4:
                    row, col = 0, k
                elif k < 8:
                    row, col = 2, k - 4
                else:
                    row, col = 4, k - 8
                x = pos[row] + col * 40
                y = pos[row + 1]
                self.m148(k + 5, x, y)
                j = _ix(O[122], k)
                locked = False
                if j == 1:
                    every = True
                    for t in range(2, J[1036]):
                        if (mm[174] & _ix(jobs, t)[243]) != 0 and not self.m91(mm, t):
                            every = False
                            break
                    locked = every
                if not locked and not self.m91(mm, j):
                    yy = y - 14
                    rec = _ix(jobs, j)
                    self.color(-1)
                    if (rec[255] & 1) == 0:
                        self.text("--/--", x + 8, yy, 10)
                    else:
                        xx = x + 8 - 3
                        self.color(-1 if _ix(mm[197], j) < _ix(mm[198], j) else GREY)
                        self.num(mm[197][j], xx, yy)
                        self.color(-1)
                        self.text("/", xx, yy, 9)
                        self.color(-16717313 if mm[198][j] < J[985] else GREY)
                        self.num(mm[198][j], xx + 18, yy)
                else:
                    self.img(x, y - 12, 56, 32, 16, 8)
                if O[100] == 1 and _ix(f97, 2) == k:
                    self.c967(x - 18, y + 4)

    def s2(self, G):                         # abilities
        O, J = self.O, self.J
        slot = O[98]
        blink = 64 + 128 * (O[95] & 1)
        m = self.m929(slot)
        if O[136]:
            self._begin()
            self.L(155, 158)
            self.color(-1)
            self.R(159)
            O[136] = False
        self._blit(G)
        f97 = O[97]
        mm = _nn(m)
        yc = self.m138(mm, 0, 80, _ix(f97, 2))
        if yc > 0 and O[100] < 22:
            if O[100] not in (0, 20, 2):
                self.c965(0, yc, blink)
            else:
                self.c967(0, yc)
        x, y = 138, 89
        if (mm[191] & 1) != 0 or mm[231] > 0:
            for k in range(10):
                i = O[113] + k
                if O[125] <= i:
                    break
                self.color(-1)
                if i == 0:
                    self.text(_ix(self.sys, 113), x, y, 9)
                else:
                    aid = _ix(J[1004], i - 1)
                    self.m137(self.m946(aid), x - 11, y, GREY if self.m871(aid) else -1)
                y += 16
            if O[100] in (1, 21):
                self.c967(x - 18, 89 + ((_ix(f97, 3) - O[113]) << 4))
            if O[113] > 0:
                self.R(160)
            if O[113] < O[125] - 10:
                self.R(161)
        else:
            self.color(-1)
            self.lines(_ix(self.sys, 44), 136, 152, 9)
        self.m1085(self.m929(slot), _ix(self.pics, _ix(O[104], slot)), 24)
        if (J[1048] & 1) == 0 and (J[1048] & 2) == 0 and O[100] in (0, 20):
            self.m149(24, 0, 224, False)
        if O[100] not in (20, 21):
            aid, s = 0, ""
            if O[100] == 0:
                if f97[2] < mm[229]:
                    aid = _ix(mm[230], f97[2])
                else:
                    aid = _ix(mm[232], f97[2] - mm[229])
            elif O[100] == 1 and f97[3] != 0:
                aid = _ix(J[1004], f97[3] - 1)
            self.color(-1)
            if aid > 0:
                a = _nn(self.m946(aid))
                s = a[35]
                if (a[47] & 2) == 0:
                    self.text(_ix(self.sys, 114), 192, 302, 12)
                    self.text(self.m150(a[36], 1, False), 216, 302, 9)
            self.lines(s, 12, 264, 9)
            return
        self.color(-1)
        self.text(_ix(self.sys, 70 + O[111]), 12, 288, 17)

    def _greyed(self, it):                   # the item list's "cannot use here" rule
        f266 = it[266]
        if f266 & 8:
            return not self.m151(10)
        grey = bool((f266 & 2) and (self.X["f356"] & 2048))
        if f266 & 1:
            t = it[260]
            if t == 0:
                return True
            if t == 13:
                return grey if self.J[897] == 3 else True
            if t == 14:
                return grey if (self.J[897] == 3 and self.X["m415"]) else True
            return grey
        if 0 < it[258] <= 23 and it[258] != 15:
            return grey
        return True

    def s3(self, G):                         # items
        O, J = self.O, self.J
        f97 = O[97]
        if O[136]:
            _put(O[142], 0, 80)
            _put(O[142], 1, 85)
            _put(O[142], 2, 83)
            self._begin()
            self.L(162, 163)
            self.color(-1)
            self.L(168, 171)
            st = O[100]
            if st in (0, 1, 2, 3, 4, 12, 13):
                self.L(164, 165)
            elif st in (5, 10):
                self.L(166, 167)
            elif st == 6:
                self.L(492, 494)
                h = self.P(90, 7)
                self.color(BLACK)
                self.fill(0, 0, 240, h)
                self.R(90)
                t = self.m950(349)
                x, y = self.P(97, 2), self.P(97, 3)
                self.color(-1)
                self.text(t, x, y, 18)
                h = self.P(90, 7)
                y2 = self.P(492, 3)
                self.window(0, h, 240, _s32(y2 - h))
                self.color(-1)
                dx = self.P(496, 2)
                for k in range(_ix(O[145], 1)):
                    self.u_pic[0] = _ix(self.pics, k + 5)
                    self.R(495, _s32(k * dx), 0)
                it = _nn(self.m935(_ix(J[1010], _ix(f97, 2))))
                self.u_str[0] = it[256]
                self.R(172)
                self.u_str[0] = it[257]
                self.R(174)
            O[136] = False
        self._blit(G)
        blink = 64 + 128 * (O[95] & 1)
        bob = _jrem(_jdiv(O[95], 6), 2)
        st = O[100]
        if st in (0, 1, 2, 3, 4, 12, 13):
            for k in range(30):
                i = (O[107] << 1) + k
                x = 4 + 116 * (k % 2)
                y = 40 + 15 * (k // 2)
                iid = _ix(J[1010], i)
                cnt = _ix(J[1009], iid)
                it = self.m935(iid) if iid > 0 else None
                if it is not None:
                    grey = self._greyed(it)
                    sy, col = (16, GREY) if grey else (8, -1)
                    if 0 < it[258] <= 24:
                        ic = _ix(ICON_MAP, it[258])
                        if 0 < ic < 27:
                            self.img(x, y + 2, 8 * (ic - 1), sy, 8, 8)
                    self.color(col)
                    self.text(it[256], x + 7, y, 9)
                    self.num(cnt, x + 115, y)
                if st not in (2, 12):
                    if st == 1 and i == _ix(f97, 3):
                        self.c965(x - 2, y + 2, blink)
                    if i == _ix(f97, 2):
                        self.c967(x - 4, y - 2)
            if O[109] > 30:
                if st in (0, 1):
                    self.m149(24, 0, 224, True)
                if O[107] > 0:
                    self.img(116, 24, 64 + (bob << 4), 0, 8, 6)
                if O[107] < _jdiv(O[109], 2) - 15:
                    self.img(116, 266, 72 + (bob << 4), 0, 8, 6)
        if 5 <= st:
            if st in (5, 10):
                r = self.P4(166)
                self.m139(r[0], r[1], _ix(f97, 4), O[108])
            elif st == 6:
                sel = _ix(f97, 4)
                iid = _ix(J[1010], _ix(f97, 2))
                f145 = O[145]
                if sel < 5:
                    dy = _s32(sel * self.P(507, 3))
                    self.R(503, 0, dy)
                    base = self.m906(sel)
                    tot = _s32(_ix(f145, sel + 2) + self.m97(iid) + base)
                    up = f145[sel + 2] > 0
                    more = tot - 99 < self.m97(iid)
                    d = 0 if O[95] & 8 else 2
                    if up:
                        self.R(501, -d, dy)
                    if more:
                        self.R(502, d, dy)
                else:
                    dy = _s32(self.P(500, 3) - self.P(503, 3))
                    self.R(503, 0, dy)
                x2, h = self.P(507, 2), self.P(507, 3)
                for k in range(5):
                    dy = _s32(k * h)
                    self.color(-1 if _s32(_ix(f145, k + 2) + self.m97(iid) + self.m906(k)) - 99 < self.m97(iid) else GREY)
                    self.u_str[0] = self.m950(k + 92)
                    self.R(497, 0, dy)
                    self.color(-1)
                    self.R(498, 0, dy)
                    self.u_str[0] = self.fmt1("%d", min(f145[k + 2], 99 - self.m906(k)))
                    self.R(499, 0, dy)
                for k in range(5):
                    dy = _s32(k * h)
                    self.u_str[0] = self.m950(k + 92)
                    self.R(497, x2, dy)
                    self.u_str[0] = self.fmt1("%d", self.m906(k))
                    self.R(504, 0, dy)
                    if f145[k + 2] != 0:
                        self.R(506, 0, dy)
                        v = min(_s32(f145[k + 2] + self.m906(k)), 99)
                        self.color(-16711936)
                        self.u_str[0] = self.fmt1("%d", v)
                        self.R(505, 0, dy)
                        self.color(-1)
                self.color(-1 if _ix(f145, 7) > 0 else GREY)
                self.R(500)
                self.color(-1)
                self.u_int[0] = _s32(_ix(J[1009], iid) - f145[7])
                self.R(173)
        if st == 12:
            self.color(-1)
            self.u_str[0] = self.m950(61 + O[110])
            self.R(174)
        elif st == 2:
            self.color(-1)
            self.u_str[0] = self.m950(128 + O[106])
            self.R(174)
        elif st != 6:
            iid = _ix(J[1010], _ix(f97, 2))
            if iid > 0:
                it = _nn(self.m935(iid))
                cnt = _ix(J[1009], iid)
                self.color(-1)
                if st in (5, 10):
                    self.u_str[0] = it[256]
                    self.u_int[0] = cnt
                    self.L(172, 173)
                self.u_str[0] = it[257]
                self.R(174)
        if st != 6:
            x = self.P(169 + O[106], 2) - 16
            y = self.P(169 + O[106], 3) - 8
            self.c965(x, y, blink if st not in (2, 12) else 255)
        if st == 4:
            iid = _ix(J[1010], _ix(f97, 2))
            if iid > 0:
                self.m141(self.m935(iid))

    def s4(self, G):                         # magic
        O, J = self.O, self.J
        slot = O[98]
        m = self.m929(slot)
        title = ""
        if O[136]:
            on = [True, True, True, True, False, False, False]
            if 2 <= O[100]:
                for k in (1, 2, 5, 6):
                    on[k] = not on[k]
            self._begin()
            for k in range(7):
                if on[k]:
                    self.R(k + 175)
            self.color(-1)
            if 2 <= O[100]:
                r = self.P4(180)
                self.text(_ix(self.members, _nn(m)[172])[171], r[0] + _jdiv(r[2], 2), r[1] + 6, 10)
            O[136] = False
        self._blit(G)
        f97 = O[97]
        if O[100] < 2:
            self.m1085(self.m929(slot), _ix(self.pics, _ix(O[104], slot)), 24)
            r = self.P4(177)
            self.window(*r)
            self.m880(r[1] + 14, r[1], r[3], O[100] == 1)
        if O[100] == 0:
            title = _ix(self.sys, 26)
            self.m149(24, 0, 224, False)
            r = self.P4(179)
            self.window(*r)
            n = J[1021]
            x, y = 26, 86
            self.color(-1)
            k = 0
            while k < 10 and k < n:
                cid = _ix(J[1023], O[113] + k)
                c = _ix(self.cmds, cid)
                if _ix(J[1022], cid):
                    self.img(x - 11, y + (k << 4) + 2, 176, 24, 8, 9)
                self.text(c[500], x - 2, y + (k << 4), 9)
                k += 1
            if n > 0:
                self.c967(x - 26, y - 2 + ((_ix(f97, 2) - O[113]) << 4))
            bob = _jrem(_jdiv(O[95], 6), 2)
            r = self.P4(179)
            x = r[0] + _jdiv(r[2], 2) - 4
            if O[113] > 0:
                self.img(x, r[1], 64 + (bob << 4), 0, 8, 6)
            if O[113] < n - 10:
                self.img(x, r[1] + r[3] - 6, 72 + (bob << 4), 0, 8, 6)
            c = _ix(self.cmds, _ix(J[1023], _ix(f97, 2)))
            self.color(-1)
            self.lines(c[501], 12, 254, 9)
        elif O[100] > 0:
            c = _ix(self.cmds, _ix(J[1023], _ix(f97, 2)))
            title = c[500]
            if O[100] == 1:
                self.m149(24, 0, 224, False)
            r = self.P4(178)
            self.m142(_ix(J[919], J[916]), r[0], r[1])
            if 2 <= O[100]:
                r = self.P4(166)
                self.m139(r[0], r[1], _ix(f97, 4), O[105] == 1)
        r = self.P4(175)
        self.color(-1)
        self.text(title, r[0] + _jdiv(r[2], 2), r[1] + 6, 10)

    def s5(self, G):                         # equip
        O, J = self.O, self.J
        slot = O[98]
        m = self.m929(slot)
        note = ""
        self.u_mem = m
        if O[136]:
            self._begin()
            self.L(182, 187)
            self.u_pic[0] = _ix(self.pics, _ix(O[104], slot))
            self.color(-1)
            self.L(188, 191)
            self.L(197, 209)
            mm = _nn(m)
            if mm[206] & 2:
                self.R(210)
            elif mm[206] & 4:
                self.R(211)
            O[136] = False
        self._blit(G)
        f97 = O[97]
        blink = 64 + 128 * (O[95] & 1)
        x = self.P(189 + _ix(f97, 2), 2) - 16
        y = self.P(189 + f97[2], 3) - 6
        self.c965(x, y, 255 if O[100] == 0 else blink)
        if m is None:
            return
        dy = _s32(self.P(193, 3) - self.P(192, 3))
        for k in range(5):
            self.color(-1 if self.m159(k, m[172]) else GREY)
            self.u_str[0] = _ix(self.sys, 73 if self.m158(k, m[172]) else k + 74)
            self.R(k + 192)
            if _ix(m[181], k) != 0:
                self.u_int[0] = m[181][k]
                self.R(212, 0, _s32(dy * k))
        self.color(-1)
        self.L(213, 222)
        listed = cur = False
        st = O[100]
        if st != 1 and st != 10:
            if st in (2, 11):
                dy = _s32(self.P(193, 3) - self.P(192, 3))
                self.c965(self.P(212, 2) - 10, _s32(self.P(212, 3) + dy * _ix(f97, 3)), blink)
                if self.m881(_ix(f97, 4)):
                    dy = _s32(self.P(201, 3) - self.P(200, 3))
                    for k in range(10):
                        yy = _s32(dy * k)
                        i = self.P(k + 213, 1)
                        col, d = -1, 1
                        if _ix(O[120], i) < _ix(O[121], i):
                            col, d = -11862198, 0
                        elif O[120][i] > O[121][i]:
                            col, d = -48582, 2
                        self.R(d + 223, 0, yy)
                        self.color(col)
                        self.u_int[0] = O[121][i]
                        self.R(226, 0, yy)
                if st == 2:
                    v = _ix(J[919], f97[4])
                    if v != 0:
                        note = _ix(self.items, v)[257]
                else:
                    note = self.m950(_ix(SORT_MESSAGES, _ix(f97, 3) * 3 + O[112]))
                listed = cur = True
        else:
            dy = _s32(self.P(193, 3) - self.P(192, 3))
            self.c967(self.P(212, 2) - 10, _s32(self.P(212, 3) + dy * _ix(f97, 3)))
            if st == 1:
                v = _ix(_ix(self.members, self.m894(slot))[181], f97[3])
                if v != 0:
                    note = _ix(self.items, v)[257]
            else:
                note = self.m950(_ix(SORT_MESSAGES, _ix(f97, 3) * 3 + O[112]))
            listed, cur = True, False
        if listed:
            self.m877(self.P(185, 2) + 19, self.P(185, 3) + 6, self.P(185, 3), self.P(185, 7), cur)
        if _nn(note) != "":
            self.color(-1)
            self.u_str[0] = note
            self.R(227)
        if st != 2 and (J[1048] & 2) == 0:
            self.m149(24, 0, 224, False)

    def m144(self, G, m, idx):               # status
        O = self.O
        p = _ix(self.pics, idx)
        self.u_mem = m
        self.u_pic[0] = p
        if O[136]:
            self._begin()
            self.L(228, 230)
            self.color(-1)
            self.u_str[0] = self.m950(151 + O[128])
            self.L(231, 232)
            self.R(233)
            mm = _nn(m)
            self._pose(mm, _nn(p))
            self.R(234)
            if O[128] == 0:
                k = 235
                while k <= 284:
                    self.color(-1)
                    if k == 238:
                        self.color(GREY)
                        self.u_int[0] = self.J[984]
                    elif k == 244:
                        self.color(-16717313)
                    elif k == 246:
                        j = mm[176]
                        self.R(246)
                        if _ix(self.jobs, j)[255] & 1:
                            if _ix(mm[197], j) >= 20:
                                self.color(YELLOW)
                                self.R(285)
                            else:
                                self.R(247)
                                self.R(248)
                                self.color(GREY if _ix(mm[198], j) == self.J[985] else -16717313)
                                self.R(249)
                        else:
                            self.R(250)
                        k = 251
                        continue
                    elif k in (253, 254):
                        j = mm[176]
                        if (_ix(self.jobs, j)[255] & 1) == 0 or _ix(mm[197], j) <= 0:
                            k += 1
                            continue
                        if k == 254:
                            self.u_int[0] = mm[197][j]
                            self.u_str[0] = self.m950(91)
                    elif k == 256:
                        self.color(self._hp_colour(mm))
                    elif k in (264, 266, 268, 270, 272):
                        i = (k - 264) // 2
                        d = _s32(_ix(mm[212], i + 2) - _ix(mm[211], i + 2))
                        if d > 0:
                            self.color(-16711936)
                        elif d < 0:
                            self.color(-65536)
                    elif k == 284:
                        self.u_int[0] = _ix(self.jobs, mm[176])[246]
                    self.R(k)
                    k += 1
            elif O[128] == 1:
                dy = _s32(self.P(294, 3) - self.P(293, 3))
                for k in range(5):
                    self.color(-1 if self.m159(k, mm[172]) else GREY)
                    self.u_str[0] = _ix(self.sys, 73 if self.m158(k, mm[172]) else k + 74)
                    self.R(k + 293)
                    if _ix(mm[181], k) != 0:
                        self.u_int[0] = mm[181][k]
                        self.R(298, 0, _s32(k * dy))
                self.m138(mm, 8, 136, -1)
                self.L(299, 300)
                self.color(-1)
                self.R(301)
                for k in range(mm[235]):
                    self.text(_ix(self.cmds, _ix(mm[236], k))[500], 148, 166 + (k << 4), 9)
            O[136] = False
        self._blit(G)
        self.R(302)
        self.R(303)

    def m145(self, G):                       # config
        O, J = self.O, self.J
        if O[136]:
            self._begin()
            self.L(304, 306)
            self.color(-1)
            self.L(307, 315)
            self.color(GREY)
            self.L(317, 320, 0, self.P(308, 3))
            self.color(GREY)
            self.L(321, 322, 0, self.P(309, 3))
            self.color(-1)
            y = self.P(310, 3)
            self.L(323, 324, 0, y)
            self.color(GREY)
            self.L(325, 330, 0, y)
            self.color(-1)
            y = self.P(311, 3)
            self.L(323, 324, 0, y)
            self.color(GREY)
            self.L(325, 330, 0, y)
            self.color(GREY)
            self.L(331, 332, 0, self.P(312, 3))
            self.color(GREY)
            self.L(333, 334, 0, self.P(313, 3))
            O[136] = False
        self._blit(G)
        self.color(-1)
        self.R(317 + J[903], 0, self.P(308, 3))
        self.R(321 + J[974], 0, self.P(309, 3))
        self.R(325 + J[975], 0, self.P(310, 3))
        self.R(325 + J[976], 0, self.P(311, 3))
        self.R(331 + J[977], 0, self.P(312, 3))
        self.R(333 + J[978], 0, self.P(313, 3))
        sel = _ix(O[97], 2)
        self.c967(self.P(308 + sel, 2) - 16, self.P(308 + sel, 3))
        self.color(-1)
        self.u_str[0] = self.m950(161 + sel)
        self.R(316)

    def _help_title(self, k):                # method_1138
        return _ix(self.J[1133], k)[0] if k < self.J[1131] else None

    def _help_pages(self, k):                # method_1136
        return _jdiv(_ix(self.J[1132], k) - 1 + 17 - 1, 17)

    def _help_lines(self, k, page):          # method_1137
        v = _s32(_ix(self.J[1132], k) - 1 - page * 17)
        if (v if v > 1 else 1) < 17:
            return v if v > 1 else 1
        return 17

    def _help_line(self, k, page, i):        # method_1139
        if k < self.J[1131] and page * 17 + i < _ix(self.J[1132], k) - 1:
            return _ix(_ix(self.J[1133], k), page * 17 + i + 1)
        return None

    def m108(self):
        self.color(BLACK)
        self.fill(0, 0, 240, 320)
        self.L(508, 509)

    def m107(self, G):                       # help
        O = self.O
        self.m108()
        f146 = O[146]
        if _ix(f146, 0) in (0, 1):
            if O[136]:
                self.g = BUF
                self.color(BLACK)
                self.fill(0, 0, 240, 320)
                self.L(508, 509)
                self.color(-1)
                self.R(510)
                h = self.P(513, 3)
                for k in range(self.J[1131]):
                    self.u_str[0] = self._help_title(k)
                    self.R(511, 0, _s32(k * h))
                self.g = G
            self.buffer()
            self.R(512, 0, _s32(_ix(f146, 2) * self.P(513, 3)))
        elif f146[0] == 2:
            if O[136]:
                self.g = BUF
                self.m108()
                self.color(-1)
                self.u_str[0] = self._help_title(_ix(f146, 2))
                self.R(514)
                h = self.P(516, 3)
                n = self._help_lines(f146[2], _ix(f146, 3))
                for k in range(n):
                    self.u_str[0] = self._help_line(f146[2], f146[3], k)
                    self.R(515, 0, _s32(k * h))
                self.u_str[0] = self.fmt1("%d", f146[3] + 1)
                self.u_str[1] = self.fmt1("%d", self._help_pages(f146[2]))
                self.L(519, 521)
                self.g = G
            self.buffer()
            if self._help_pages(f146[2]) > 1:
                self.L(517, 518)
        O[136] = False

    # --------------------------------------------------------------- shop ---
    def m112(self):
        return 0 < self.O[100] <= 5

    def m113(self):
        return 6 <= self.O[100] <= 8

    def m117(self, G):
        O, J = self.O, self.J
        if O[136]:
            self._begin()
            for k in range(4):
                self.R(k + 388)
            for k in range(4):
                self.color(-1)
                self.text(_ix(self.sys, k + 200), 20 + k * 40, 54, 9)
            if not O[116]:
                self.color(GREY)
                self.text(_ix(self.sys, 201), 60, 54, 9)
            r = self.P4(388)
            self.color(-1)
            name = MT.expand(_ix(self.f286, J[927]), self._tag)
            self.text(name, r[0] + _jdiv(r[2], 2), r[1] + 6, 10)
            if self.m112():
                if J[925] == 0:
                    for k in (392, 393, 394, 395):
                        self.R(k)
                else:
                    for k in (392, 393, 397):
                        self.R(k)
            elif self.m113():
                for k in (396, 394, 395):
                    self.R(k)
            self.g = G
        O[136] = False
        self._blit(G)
        f97 = O[97]
        title = _ix(SHOP_TITLES, O[100])
        self.color(-1)
        self.text(self.m950(title), 12, 30, 9)
        self.color(-1)
        self.num(self.m891(), 228, 54)
        blink = 64 if O[95] & 1 else 192
        self.c965(20 + 40 * _ix(f97, 0) - 16, 54, 255 if O[100] == 0 else blink)
        st = O[100]
        if st == 1:
            self.m118()
            n = J[926] if J[926] < 10 else 10
            y = 82
            for k in range(n):
                v = _ix(J[928], O[113] + k)
                col = -1
                if J[925] == 0:
                    it = _ix(self.items, v)
                    s, price, ic = it[256], it[259], _ix(ICON_MAP, it[258])
                else:
                    mg = _ix(self.magic, v)
                    col = GREY if self.m996(v) else -1
                    s, price, ic = mg[148], mg[152], 24 + (mg[150] - 1)
                self.color(col)
                self.text(s, 24, y, 9)
                if ic != 0:
                    self.img(16, y + 2, _shl(ic - 1, 3), 8, 8, 8)
                self.num(price, 176, y)
                if _ix(f97, 1) == O[113] + k:
                    self.c967(2, y)
                y += 16
            if n < J[926]:
                r = self.P4((4 if J[925] == 0 else 8) + 388)
                a = 64 + ((_jdiv(O[95], 8) & 1) << 4)
                x = r[0] + _jdiv(r[2], 2) - 4
                if O[113] > 0:
                    self.img(x, r[1], a, 0, 8, 6)
                if O[113] + (10 - J[926]) != 0:
                    self.img(x, r[1] + r[3] - 6, a + 8, 0, 8, 6)
            self.m120()
            self.m121()
            self.m122()
        elif st in (2, 4):
            self.m118()
            self.m119()
            self.m120()
            self.m121()
            self.m122()
        elif st in (3, 5):
            self.m118()
            mg = _ix(self.magic, _ix(f97, 3))
            n = _ix(f97, 4)
            ic = 24 + (mg[150] - 1)
            if ic != 0:
                self.img(26, 97, _shl(ic - 1, 3), 8, 8, 8)
            self.color(-1)
            self.text(mg[148], 36, 95, 9)
            self.c967(8, 95)
            self.color(-1)
            self.num(n, 150, 115)
            self.text(_ix(self.sys, 203), 150, 115, 9)
            self.m120()
        elif st == 6:
            r = self.P4(392)
            self.m879(r[1], r[3])
            if 20 < J[915]:
                self.m149(self.P(398, 3), self.P(398, 2), self.P(399, 2), True)
            self.m120()
            self.m121()
            self.m123()
        elif st in (7, 8):
            self.m119()
            self.m120()
            self.m121()
            self.m123()
        if O[118]:
            self.m141(self.m935(O[119]))

    def m118(self):                          # the party column + equip arrows
        O = self.O
        bob = (0, 1, 2, 2)
        b = _ix(bob, _jdiv(_jrem(O[95], 8), 2))
        for k in range(5):
            if self.m894(k) != -1:
                y = 84 + (k << 5)
                self.m148(_ix(O[104], k), 204, y)
                y += 9
                t = _ix(O[114], k)
                if t == 4:
                    self.img(195, y - 2, 176, 24, 8, 9)
                elif t == 2:
                    self.img(195, y - 6 - b, 96, 0, 8, 8)
                elif t == 1:
                    self.img(195, y, 144, 0, 8, 8)
                elif t == 3:
                    self.img(195, y + 6 + b, 104, 0, 8, 8)

    def m119(self):
        O = self.O
        x = (24 if O[100] in (7, 8) else 0) + 36
        f97 = O[97]
        n, iid, cnt = _ix(f97, 2), _ix(f97, 3), _ix(f97, 4)
        it = _ix(self.items, iid)
        ic = _ix(ICON_MAP, it[258])
        if ic != 0:
            self.img(x - 10, 97, (ic - 1) << 3, 8, 8, 8)
        self.color(-1)
        self.text(it[256], x, 95, 9)
        self.c967(x - 10 - 18, 95)
        self.color(-1)
        self.text(_ix(self.sys, 208), x + 112, 95, 9)
        self.num(n, x + 112 + 24, 95)
        self.color(-1)
        self.num(cnt, 150, 115)
        self.text(_ix(self.sys, 203), 150, 115, 9)
        for k in range(2):
            self.color(-1)
            self.text(_ix(self.sys, k + 205), 40, 160 + k * 14, 9)

    def m120(self):
        J, f97 = self.J, self.O[97]
        if J[925] != 0 and not self.m113():
            self.m142(_ix(J[928], _ix(f97, 1)), self.P(397, 2), self.P(397, 3))
        else:
            i = _ix(f97, 1)
            v = _ix(J[928], i) if self.m112() else _ix(J[919], i)
            s = _ix(self.items, v)[257]
            self.color(-1)
            self.lines(s, 12, 296, 17)

    def m121(self):
        if self.J[925] != 1 or not self.m112():
            if self.O[117]:
                self.color(-1)
                self.text(_ix(self.sys, 209), 12, 254, 9)
                self.num(self.O[115], 114, 254)

    def m122(self):
        if self.J[925] != 1:
            i = _ix(self.O[97], 3)
            n = _ix(self.J[1009], i) if i != -1 else 0
            self.color(-1)
            self.text(_ix(self.sys, 204), 134, 254, 9)
            self.num(n, 222, 254)

    def m123(self):
        it = _ix(self.items, _ix(self.O[97], 3))
        n = 1 if it[269] & 16 else _jdiv(it[259], 2)
        self.color(-1)
        self.text(_ix(self.sys, 207), 134, 254, 9)
        self.num(n, 202, 254)
        self.text(_ix(self.sys, 203), 202, 254, 9)

    # ------------------------------------------------- party select (14) ---
    def m146(self):
        O, J = self.O, self.J
        f147 = O[147]
        self.color(BLACK)
        self.fill(0, 0, 240, 320)
        self.L(453, 457)
        self.color(-1)
        self.R(458)
        i = self.m894(_ix(f147, 3)) if _ix(f147, 1) == 0 else _ix(J[919], _ix(f147, 4))
        if i != -1:
            p, m = _ix(self.pics, i), _ix(self.members, i)
            self._pose(m, _nn(p))           # the bytecode poses each sprite (the decompile drops it)
            self.u_pic[0] = p
            self.u_mem = m
            self.raw_level = True            # j.a:Z — the job level as a number, even ≥ 20
            self.L(459, 473)
            self.raw_level = False
        t = 344
        if f147[2] > 1:
            t = 345 + J[997]
        self.u_str[0] = self.m950(t)
        self.R(474)
        for k in range(5):
            i = self.m894(k)
            if i != -1:
                p, m = _ix(self.pics, i), _ix(self.members, i)
                self._pose(m, _nn(p))
                self.u_pic[0] = p
                self.u_mem = m
                dy = _s32(k * self.P(480, 3))
                self.color(-1 if (m[185] & 128) == 0 else GREY)
                self.L(477, 479, 0, dy)
        self.color(-1)
        k = 0
        while k < 6 and k < J[915]:
            if O[113] + k == 0:
                i = self.m894(f147[3])
                self.color(-1 if self.m992() > 1 and i != -1 else GREY)
                self.R(481)
                self.color(-1)
            else:
                i = _ix(J[919], O[113] + k)
                if i != -1:
                    p, m = _ix(self.pics, i), _ix(self.members, i)
                    self._pose(m, _nn(p))
                    self.u_pic[0] = p
                    self.u_mem = m
                    dy = _s32(k * self.P(485, 3))
                    self.L(482, 484, 0, dy)
            k += 1

    def s14(self, G):
        O, J = self.O, self.J
        f147 = O[147]
        if _ix(f147, 0) == 0:
            if O[136]:
                self.g = BUF
                self.m146()
                self.g = G
            self.buffer()
            if _ix(f147, 2) > 1:
                self.m149(self.P(475, 3), self.P(475, 2), self.P(476, 2), True)
            if _ix(f147, 1) == 1:
                if O[113] > 0:
                    self.R(486)
                if J[915] - O[113] > 6:
                    self.R(487)
            x, y, h = self.P(488, 2), self.P(488, 3), self.P(480, 3)
            a = 64 + 128 * (O[95] & 1) if f147[1] == 1 else 255
            self.c965(x, _s32(y + _ix(f147, 3) * h), a)
            if f147[1] == 1:
                x, y, h = self.P(489, 2), self.P(489, 3), self.P(485, 3)
                y = _s32(y + (_ix(f147, 4) - O[113]) * h)
                if _ix(J[919], f147[4]) == -1:       # the bytecode's "+6 on an empty row" (the
                    y = _s32(y + 6)                  # decompile drops it)
                self.c967(x, y)
        elif f147[0] == 1:
            if _ix(f147, 1) == 0:
                i = self.m894(_ix(f147, 3))
                m = self.m929(f147[3])
                arrows = self.m992() > 1
            else:
                i = _ix(J[919], _ix(f147, 4))
                m = _ix(self.members, i)
                arrows = J[915] > 2
            self.m144(G, m, i)
            if arrows:
                self.m149(self.P(490, 3), self.P(490, 2), self.P(491, 2), True)
        O[136] = False

    # ---------------------------------------------------- name entry (15) ---
    def m147(self, G):
        O = self.O
        v8 = 0
        if O[136]:
            self._begin()
            self.L(400, 403)
            self.color(-1)
            self.u_str[0] = O[135]
            self.L(404, 405)
            x0, y0 = self.P(403, 2), self.P(403, 3)
            self.color(-1)
            self.L(407, 411, x0, y0)
            x0 += 20
            y0 += 16
            for r in range(10):
                v8 = 0
                y = y0 + (r << 4)
                for c in range(10):
                    ch = _ix(_ix(O[130], r), c)
                    if ch > 0:
                        if 5 <= c:
                            v8 = 12
                        self.text(chr(ch & 0xFFFF), x0 + c * 20 + v8, y, 9)
            O[136] = False
        self._blit(G)
        f97 = O[97]
        v9 = _ix(_ix(O[130], _ix(f97, 4)), _ix(f97, 3))
        x0, y0 = self.P(403, 2), self.P(403, 3)
        if v9 < 0:
            k = 407 + abs(_s32(v9 + 1))
            x, y = _s32(self.P(k, 2) + x0), _s32(self.P(k, 3) + y0)
        else:
            x0 += 20
            y0 += 16
            if 5 <= f97[3]:
                v8 = 12
            x = x0 + f97[3] * 20 + v8
            y = y0 + (f97[4] << 4)
        self.c966(x - 16, y - 2)
        self.u_pic[0] = _ix(self.pics, 0)
        self.R(406)
        x0 = self.P(406, 2) + 20
        y = self.P(406, 3) - 6
        self.color(-1)
        for k in range(5):
            s = _nn(_ix(O[129], k))
            d = 0
            if len(s) == 0:
                s, d = "＿", 2
            self.text(s, x0 + k * 12, y + d, 9)
        n = 4 if 4 < O[131] else O[131]
        x = x0 + n * 12 + 2
        a = 64 + ((O[95] >> 3 & 1) << 4)
        self.img(x, y - 6 - 3, a + 8, 0, 8, 6)
        self.img(x, y + 14 + 2, a, 0, 8, 6)


def _tdiv(a: int, b: int) -> int:
    """Java ``long / long`` (toward zero)."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


# ------------------------------------------------------------------ running ---
def run(world: dict, case: dict) -> dict:
    """``method_135`` on a world + case: ``{"list": the display list, "err": Java error,
    "f136": the redraw flag after}``."""
    m = MenuModel(world, case)
    err = False
    try:
        m.draw("target")
    except (IndexError, JavaNull, JavaArithmetic, ValueError):
        err = True
    return {"list": m.rec.calls, "err": err, "f136": bool(m.O[136])}


# ------------------------------------------------------------------ synthetic worlds ---
PIECES = ("A", "Hi", "HP", "Gil", "ﾌｧｲｱ", "テスト", "ポーション", " ", "-", "ab cd", "Ｆ", "１２", "ｱｲｳ",
          "!?", "Bartz", "x", "Lv", "MP", "/", ":", "ケアル", "ソード")


def rand_text(g: random.Random, lo=1, hi=3, nl=False) -> str:
    out = []
    for _ in range(g.randint(lo, hi)):
        k = g.random()
        if k < 0.55:
            out.append(g.choice(PIECES))
        elif k < 0.7:
            out.append("".join(chr(g.randint(0x3041, 0x3093)) for _ in range(g.randint(1, 5))))
        elif k < 0.85:
            out.append("".join(g.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")
                               for _ in range(g.randint(1, 8))))
        else:
            out.append("".join(chr(g.randint(0x30a1, 0x30f6)) for _ in range(g.randint(1, 6))))
        if nl and g.random() < 0.2:
            out.append("\n")
    return "".join(out)


#: kind-5 selectors that read the member alone (10, 11, 12, 14, 18, 34 take the job from
#: ``field_1076[0]``)
MEMBER_SELECTORS = tuple(k for k in range(34) if k not in (10, 11, 12, 14, 18))

#: layout record kinds and how often a synthetic table has them
KIND_W = ((0, 4), (1, 14), (2, 4), (3, 8), (4, 12), (5, 16), (6, 6), (7, 3), (8, 8), (9, 6), (10, 3),
          (11, 5), (12, 6), (13, 3), (14, 2))


def _kind(g):
    t = g.randrange(sum(w for _, w in KIND_W))
    for k, w in KIND_W:
        if t < w:
            return k
        t -= w
    return 0


def synth_layout(g: random.Random, n: int, n_sys: int, slots: Sequence[int]) -> bytes:
    out = bytearray(n.to_bytes(2, "big", signed=True))
    for _ in range(n):
        k = _kind(g)
        v5 = {1: lambda: g.randrange(n_sys), 2: lambda: g.choice(tuple(slots)),
              4: lambda: g.choice((0, 0, 1, 1, 2, 3, g.randrange(16))),
              5: lambda: g.choice(MEMBER_SELECTORS) if g.random() < 0.98 else g.choice((10, 11, 12, 14, 18, 34, 40)),
              6: lambda: g.choice((0, 0, 0, 1, 2)), 7: lambda: g.choice((0, 10, 11, 12)),
              8: lambda: g.choice((0, 0, 1, 2, 3)), 9: lambda: g.randrange(6),
              10: lambda: g.choice((0, 1, 2)), 11: lambda: g.choice((0, 4, 5, 6, 7, 8, 9, 9)),
              12: lambda: g.randrange(26), 13: lambda: g.randrange(4)}.get(k, lambda: g.randrange(8))()
        x = g.randrange(256)
        y = g.choice((g.randint(0, 320), g.randint(0, 320), g.randint(-20, 340)))
        v6, v7 = g.randrange(256), g.randrange(256)
        v8 = g.choice((g.randint(0, 240), g.randint(6, 120), 16))
        v9 = g.choice((g.randint(0, 320), g.randint(6, 80), 8, -3))
        fl = g.choice((0, 9, 9, 10, 12, 17, 18, 33, 1, 2, 4, 16, 32)) | (64 if g.random() < 0.15 else 0) | (
            128 if g.random() < 0.3 else 0)
        out += bytes([k]) + v5.to_bytes(2, "big", signed=True) + bytes([x]) + y.to_bytes(2, "big", signed=True)
        out += bytes([v6, v7, v8]) + v9.to_bytes(2, "big", signed=True) + bytes([fl])
    for i in range(213, min(223, n)):        # the equip screen reads these records' v5 as a stat index
        p = 2 + 12 * i
        out[p] = 12
        out[p + 1:p + 3] = g.randrange(13).to_bytes(2, "big", signed=True)
    return bytes(out)


def synth_world(seed: int, dims: dict) -> dict:
    """The tables a vector's menus read, from *seed*: system strings, the layout table, jobs,
    items, magic, abilities, commands, the 16-kind spells, members, the experience table and
    the shop names (``class_10.field_286``); *dims* are the jar's array sizes."""
    g = random.Random(seed)
    n_sys = dims["n_sys"]
    sys_ = []
    tags = ("<usv0>", "<usv1>", "<usm0>", "<usm1>", "<job2>", "<ite3>", "<cha1>", "<abp2>", "<mag4>",
            "<abc1>")
    for k in range(n_sys):
        s = rand_text(g, 1, 2)
        if g.random() < 0.06:
            s = s + g.choice(tags) + rand_text(g, 0, 1)
        sys_.append(s)
    digits = g.choice(([str(k) for k in range(10)], [chr(0xff10 + k) for k in range(10)]))
    for k in range(10):
        sys_[230 + k] = digits[k]
    n_jobs = dims["n_jobs"]
    ja = dims["job_arr"]
    jobs = []
    for k in range(n_jobs):
        jobs.append({241: rand_text(g, 1, 2), 242: rand_text(g, 1, 2), 243: g.getrandbits(8) if g.random() < 0.5 else 0,
                     246: g.getrandbits(23), 251: [g.choice((0, 10, 99, 250, g.randint(0, 9999))) for _ in range(ja)],
                     252: [g.choice((0, 0, 1, 1, 2, 2, 3)) for _ in range(ja)],
                     253: [g.choice((1, 1, 0, 2, g.randrange(dims["n_abil"]))) for _ in range(ja)],
                     255: g.choice((0, 1, 1, 1, 3, 2, 3))})
    for k in range(ja):                      # kind-2 entries need a magic id
        for j in jobs:
            if j[252][k] == 2:
                j[253][k] = g.randrange(dims["n_magic"])
            elif j[252][k] == 1:
                j[253][k] = g.randrange(dims["n_abil"])
    items = []
    for k in range(640):
        items.append({256: rand_text(g, 1, 2), 257: rand_text(g, 1, 4, nl=True),
                      258: g.choice(tuple(range(26)) + (1, 2, 3, 15, 24, 25)),
                      259: g.choice((0, 1, 50, 300, g.randint(0, 99999))), 260: g.choice(tuple(range(17))),
                      266: g.choice((0, 0, 1, 2, 3, 8, g.randrange(16))), 269: g.randrange(32),
                      275: [g.randint(0, 99) for _ in range(dims["item275"])],
                      276: g.choice((0, 0, g.getrandbits(20)))})
    magic = []
    for k in range(dims["n_magic"]):
        magic.append({148: rand_text(g, 1, 2), 149: rand_text(g, 1, 4, nl=True),
                      150: g.choice((0, 1, 2, 3, 4, 16, 16, 1)), 151: g.randrange(10),
                      152: g.choice((0, 100, g.randint(0, 99999))), 153: g.choice((0, 1, 2, 3)),
                      154: g.randint(0, 999)})
    abil = [{34: rand_text(g, 1, 2), 35: rand_text(g, 1, 3, nl=True), 36: g.choice((1, 1, 1, 2, 3)),
             47: g.randrange(4), 51: g.randrange(2)} for _ in range(dims["n_abil"])]
    cmds = [{500: rand_text(g, 1, 2), 501: rand_text(g, 1, 4, nl=True)} for _ in range(dims["n_cmds"])]
    sp16 = []
    for _ in range(dims["n_sp16"]):
        k1, k2 = g.choice((1, 2, 0)), g.choice((1, 2, 0))
        pick = lambda kk: g.randrange(dims["n_cmds"] if kk == 1 else dims["n_magic"])   # noqa: E731
        sp16.append({439: g.randrange(dims["n_magic"]), 441: [k1, pick(k1), k2, pick(k2)]})
    ma = {int(k): v for k, v in dims["mem_arr"].items()}
    members = []
    for k in range(20):
        hpmax = g.choice((1, 8, 80, 999, 9999))
        stats = [g.randint(0, 999) for _ in range(ma[212])]
        stats[0] = hpmax
        members.append({
            171: rand_text(g, 1, 1), 172: k, 174: g.getrandbits(8), 176: g.randrange(min(n_jobs, ma[197])),
            177: g.randint(0, 10 ** 6), 181: [g.choice((0, 0, g.randrange(1, 640))) for _ in range(5)],
            182: g.choice((0, 0, g.randrange(32))), 185: g.choice((0, 128, g.randrange(256))),
            191: g.randrange(2), 196: g.randint(0, 999),
            197: [g.choice((0, 1, 5, 18, 19, 20, 25, g.randint(0, 25))) if g.random() < 0.995 else -1
                  for _ in range(ma[197])],
            198: [g.choice((1, 5, 20, 21, g.randint(0, 25))) for _ in range(ma[198])],
            199: [g.randint(-5, 9999) for _ in range(ma[199])], 200: g.choice((0, 1, 50, 98, 99, g.randint(0, 99))),
            201: g.choice((0, 1, hpmax // 8, hpmax // 8 + 1, hpmax, g.randint(0, hpmax))),
            202: g.randint(0, 999), 203: g.choice((0, 0, 128, g.getrandbits(16))), 206: g.randrange(8),
            208: g.randrange(2), 211: [g.randint(0, 999) for _ in range(ma[211])], 212: stats,
            229: g.choice((0, 1, 2, 3)), 230: [g.randrange(1, dims["n_abil"]) for _ in range(ma[230])],
            231: g.choice((0, 1, 2, 3)), 232: [g.choice((0, g.randrange(1, dims["n_abil"]))) for _ in range(ma[232])],
            235: g.choice((0, 1, 2, 4)), 236: [g.randrange(dims["n_cmds"]) for _ in range(ma[236])]})
    exp = bytes(g.getrandbits(8) for _ in range(dims["n_exp"]))
    f286 = [rand_text(g, 1, 2) for _ in range(dims["n_286"])]
    layout = synth_layout(g, dims["n_layout"], n_sys, dims.get("slots", (0,)))
    return {"sys": sys_, "layout": layout, "jobs": jobs, "items": items, "magic": magic, "abil": abil,
            "cmds": cmds, "sp16": sp16, "members": members, "exp": exp, "f286": f286}


def world_hash(world: dict) -> str:
    """SHA-256 of a world's canonical JSON (vectors pin the generator with it)."""
    import hashlib
    import json
    w = {k: (v.hex() if isinstance(v, (bytes, bytearray)) else v) for k, v in world.items()}
    return hashlib.sha256(json.dumps(w, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


_WORLDS: Dict[int, dict] = globals().get("_WORLDS", {})   # kept when the module is re-executed


def replay(vec: dict, dims: Optional[dict] = None):
    """(the model's output == ``vec["expect"]``, the model's output) for one vector (*dims*: the
    fixture's, or the vector's own ``"dims"``)."""
    import json
    dims = dims if dims is not None else vec["dims"]
    seed = vec["world"]
    if seed not in _WORLDS:
        if len(_WORLDS) > 8:
            _WORLDS.clear()
        _WORLDS[seed] = synth_world(seed, dims)
    got = json.loads(json.dumps(run(_WORLDS[seed], vec["case"])))
    return got == vec["expect"], got


__all__ = ["SCHEMA", "MenuModel", "run", "replay", "synth_world", "synth_layout", "world_hash", "rand_text",
           "Unsynth", "pic_fields", "pic_compact", "dense", "sparse", "ICON_MAP", "SORT_MESSAGES",
           "SHOP_TITLES"]
