"""FFL Mobile's battle text — ``class_16`` (``c`` in the jar): the top message (``method_592`` /
``593``), the bottom message's typewriter (``method_595`` / ``596`` / ``597``, with its ``<C n>``
colour, ``<E>`` end, ``<K>`` key, ``<S n>`` speed and ``<W n>`` wait tags), the windows behind it
(``method_578`` / ``579`` / ``580``), the party and enemy windows (``method_699``; ``method_701``
with ``method_698``'s overlap check and the enemy groups) and the result window (``method_556``),
as the DoJa calls they make.

Reference model, verified on the jar under the JVM oracle (``tools/mobile_btltext_oracle.py``;
``docs/formats/battle_text.md`` §Mobile).  Built on :class:`ffd.mobile.menu_text.MenuModel` (the
layout engine, the text and window routines): a case adds ``class_16``'s statics (``"c"``, by
decompile field number), the 13 actors (``class_17``: on, member, id, status, flags, position, the
picture's size) and the monsters' names.
"""

from __future__ import annotations

import random
from typing import Optional

from ffd.mobile import menu_text as MM
from ffd.mobile import text_layout as TL

SCHEMA = "fforacle.mobile.btltext/1"
BUF = MM.BUF
#: ``class_20.field_872``: the message colours of ``<C n>`` (a code literal)
COLOURS = (-1, -16777216, -65536, -16711936, -16776961, -256, -65281, -16711681, -8355712, -32640,
           -8323200, -8355585, -128, -32513, -8323073, -8388608, -16744448, -16777088, -8355840, -8388480,
           -16744320, -947316, -16711808, -32768, -8372224, -6926270, -14933462)
KEY_OK = 1048608                           # the key mask method_597 / 594 wait for
_s32, _jdiv, _jrem, _ix, _nn = MM._s32, MM._jdiv, MM._jrem, MM._ix, MM._nn


class JavaNumberFormat(ValueError):
    """``Integer.parseInt`` of a tag's argument failed."""


def _parse_int(s: str) -> int:
    t = s[1:] if s[:1] in "+-" else s
    if not t or not all("0" <= c <= "9" for c in t):
        raise JavaNumberFormat(s)
    v = int(s)
    if not -2 ** 31 <= v < 2 ** 31:
        raise JavaNumberFormat(s)
    return v


class BattleTextModel(MM.MenuModel):
    """One program of ``class_16`` text routines on a world + case."""

    def __init__(self, world: dict, case: dict, rec=None):
        super().__init__(world, case, rec)
        self.C = MM.Rec({int(k): MM.dense(v) for k, v in case["c"].items()})
        self.acts = [MM.Rec({int(k): v for k, v in a.items()}) for a in case["acts"]]
        self.monsters = list(world.get("monsters", ()))

    # ------------------------------------------------------------ helpers ---
    def act_member_name(self, a) -> str:
        """``actor.field_685.field_171``: the actor's member's name (a null member throws)."""
        return _ix(self.members, _nn(a[685]))[171]

    # ------------------------------------------------------------ top message ---
    def top(self, s: str, t: int) -> None:                 # method_592
        C = self.C
        C[578] = True
        C[579] = t
        if t > 0:
            C[579] = max(1, _jdiv(_s32(t * C[606]), 16))
        self.g = BUF
        self.window(0, 136, 240, 24)
        self.color(-1)
        self.text(s, 120, 142, 10)

    def top_icon(self, s: str, icon: int) -> None:         # method_593
        C = self.C
        C[578] = True
        C[579] = -1
        self.g = BUF
        self.window(0, 136, 240, 24)
        self.color(-1)
        if 0 < icon < 27:
            w = _s32(TL.FONT.bbox_width(_nn(s)) + 8)
            x = _jdiv(240 - w, 2)
            self.img(x, 144, 8 * (icon - 1), 8, 8, 8)
            self.text(s, x + 8, 142, 9)
        else:
            self.text(s, 120, 142, 10)

    # ------------------------------------------------------------ bottom message ---
    def bottom(self, s: Optional[str]) -> None:            # method_595
        C = self.C
        C[580], C[581], C[582] = True, False, s
        C[583], C[584], C[585], C[586], C[587], C[588], C[589] = 0, 16, 12, 0, 0, 0, 0
        C[590], C[591] = False, -1
        self.g = BUF
        self.window(0, 160, 240, 136)

    def bottom_end(self) -> None:                          # method_596
        C = self.C
        C[580], C[581], C[582] = False, True, None
        if C[608] & 65536:
            if C[608] & 524288:
                self.windows_party()
            elif C[608] & 131072:
                self.windows_plain()
            elif C[608] & 262144:
                self.windows_actor()

    def _key(self) -> bool:                                # class_20.method_1058(KEY_OK)
        return (KEY_OK & self.J[886]) != 0

    def bottom_step(self) -> None:                         # method_597
        C = self.C
        self.g = BUF
        C[587] = _s32(C[587] + 1)
        s = C[582]
        if C[590]:
            if self._key():
                C[590] = False
                if s is not None and C[583] >= len(s):
                    C[581] = True
                    self.window(0, 160, 240, 136)
            return
        if C[589] > 0:
            C[589] -= 1
            return
        if s is not None and C[583] >= len(s):
            if self._key():
                C[581] = True
                self.window(0, 160, 240, 136)
            return
        C[586] = _s32(C[586] + 1)
        if C[586] < C[588]:
            return
        C[586] = 0
        if s is None:
            return
        while C[583] < len(s):
            ch = s[C[583]]
            C[583] += 1
            if ch in ";\n":
                C[585] = _s32(C[585] + 16)
                C[584] = 16
                continue
            if ch == "<":
                found, body, p = False, "", C[583]
                while p < len(s):
                    c3 = s[p]
                    p += 1
                    if c3 == "<":
                        break
                    if c3 == ">":
                        found = True
                        break
                    body += c3
                if found and body:
                    t = body[0]
                    if t == "C":
                        n = _parse_int(body[1:])
                        C[583] = p
                        C[591] = _ix(COLOURS, n)
                        continue
                    if t == "E":
                        C[581] = True
                        self.window(0, 160, 240, 136)
                        C[583] = len(s)
                        return
                    if t == "K":
                        C[583] = p
                        C[590] = True
                        return
                    if t == "S":
                        n = _parse_int(body[1:])
                        C[583] = p
                        C[588] = n
                        continue
                    if t == "W":
                        n = _parse_int(body[1:])
                        C[583] = p
                        C[589] = n
                        return
            one = ch
            self.color(C[591])
            self.text(one, C[584], 160 + C[585], 9)
            C[584] = _s32(C[584] + TL.string_width(one))
            if C[588] > 0:
                break

    # ------------------------------------------------------------ the windows ---
    def windows_plain(self) -> None:                       # method_578
        self.g = BUF
        self.window(0, 160, 240, 96)
        self.window(0, 256, 240, 40)
        self.C[608] |= 131072

    def windows_actor(self) -> None:                       # method_579
        self.g = BUF
        self.window(0, 160, 240, 26)
        self.window(0, 186, 240, 70)
        self.window(0, 256, 240, 40)
        self.color(-1)
        k = self.C[558]
        if k is not None:
            self.text(self.act_member_name(_ix(self.acts, k)), 8, 167, 9)
            self.C[608] |= 262144

    def windows_party(self) -> None:                       # method_580
        self.g = BUF
        self.color(MM.BLACK)
        self.fill(0, 160, 240, 136)
        self.window(0, 160, 160, 136)
        self.window(160, 160, 80, 136)
        self.R(433, 0, 160)
        self.R(434, 0, 160)
        for k in range(5):
            y = 170 + k * 25 + 1
            self.color(MM.GREY)
            self.line(2, y - 2, 156, y - 2)
            self.line(162, y - 2, 236, y - 2)
            a = _nn(_ix(self.acts, k))
            if a[683]:
                self.color(-1)
                self.text(_ix(self.members, a[686])[171], 6, y, 9)
        self.C[608] |= 524288

    def party(self, G: str = "target") -> None:            # method_699
        self.g = G
        self.window(117, 184, 123, 136)
        self.R(413)
        self.R(414)
        for k in range(5):
            y = 194 + k * 25 + 1
            self.color(MM.GREY)
            self.line(119, y - 2, 236, y - 2)
            a = _nn(_ix(self.acts, k))
            if a[683]:
                self.color(-1)
                self.text(_ix(self.members, a[686])[171], 122, y, 9)
                if 1 < self.n_img and 1 in self.slots:
                    self.rec.draw_image(self.g, "slot1", 187, y + 12 + 1, 0, 64, 48, 7)
                else:
                    self.rec.add(self.g, "drawImage", None, 255, 187, y + 12 + 1, 0, 64, 48, 7)

    def overlap(self) -> None:                             # method_698
        for k in range(5, 13):
            a = _nn(_ix(self.acts, k))
            if not (a[683] and (a[721] & 192) == 0):
                continue
            w, h = a[832], a[833]
            x2 = _s32(a[813] + _jdiv(w, 2))
            top = _s32(a[814] - _jdiv(h, 2))
            bot = _s32(top + h - 1)
            a[716] = 0
            for j in range(5, 13):
                if j == k:
                    continue
                b = _nn(_ix(self.acts, j))
                if b[683] and (b[721] & 192) == 0:
                    bx = _s32(b[813] + _jdiv(b[832], 2))
                    btop = _s32(b[814] - _jdiv(b[833], 2))
                    bbot = _s32(btop + b[833] - 1)
                    if x2 < bx and bot > btop and top < bbot:
                        a[716] = 1
                        break

    def enemies(self, G: str = "target") -> None:          # method_701
        self.overlap()
        groups = _nn(self.C[660])
        for k in range(5):
            row = _ix(groups, k)
            row[0], row[1] = -1, 0
        hidden = n = 0
        for k in range(5, 13):
            a = _ix(self.acts, k)
            if a[683] and (a[721] & 192) == 0:
                if a[722] & 65536:
                    hidden += 1
                else:
                    for g in range(5):
                        row = groups[g]
                        if row[0] == a[686]:
                            row[1] += 1
                            break
                        if row[0] == -1:
                            row[0] = a[686]
                            row[1] += 1
                            n += 1
                            break
        if hidden > 0:
            row = _ix(groups, n)
            row[0], row[1] = 223, hidden
        self.g = G
        self.window(0, 184, 117, 136)
        self.color(-1)
        k2 = 0
        for g in range(5):
            row = groups[g]
            if row[0] != -1:
                y = 194 + k2 * 25 + 1
                self.text(_nn(_ix(self.monsters, row[0])), 6, y, 9)
                if row[1] > 1:
                    self.num(row[1], 112, y)
                k2 += 1

    # ------------------------------------------------------------ the result ---
    def result(self) -> None:                              # method_556
        C, J = self.C, self.J
        st = C[547]
        if st == 0:
            self.g = BUF
            self.color(MM.BLACK)
            self.fill(0, 0, 240, 320)
            self.window(0, 0, 240, 24)
            self.window(0, 24, 240, 80)
            self.color(-1)
            self.text(self.m950(264), 120, 6, 10)
            for k in range(10):
                i, cnt = _ix(C[625], k), _ix(C[626], k)
                if i > 0 and cnt > 0:
                    x = 3 if k & 1 == 0 else 120
                    y = 30 + 14 * (k >> 1)
                    if 0 < i < 640:
                        full = _ix(J[1009], i) < 99
                        it = _nn(self.m935(i))
                        self.color(-1)
                        ic = _ix(MM.ICON_MAP, it[258])
                        if 0 < ic < 27:
                            self.img(x, y + 2, 8 * (ic - 1), 8 if full else 16, 8, 8)
                        self.text(it[256], x + 8, y, 9)
                        self.num(cnt, x + 116, y)
            for k in range(10):                            # the items go to the bag
                if C[625][k] > 0 and C[626][k] > 0:
                    self.add_item(C[625][k], C[626][k])
            C[547] = 2                                     # (method_643(6): the key wait)
            return
        if st == 2:
            C[548] = _s32(C[548] + 24)
            if C[548] > 255:
                C[548] = 255
                C[547] = 100
            return
        if st == 100:
            C[546] = 3

    def add_item(self, i: int, n: int) -> int:             # class_20.method_888
        J = self.J
        old = _ix(J[1009], i)
        if _nn(_ix(self.items, i))[258] == 25:
            return n
        J[1009][i] = max(min(_s32(old + n), 99), 0)
        if J[1009][i] == 0:
            for k in range(640):
                if _ix(J[1010], k) == i:
                    J[1010][k] = 0
                    break
        elif old == 0:
            for k in range(640):
                if _ix(J[1010], k) == 0:
                    J[1010][k] = i
                    break
        return _s32(n - (J[1009][i] - old))

    # ------------------------------------------------------------ state ---
    def state(self) -> dict:
        C = self.C
        return {"c": [C.get(k) for k in (578, 579, 580, 581, 583, 584, 585, 586, 587, 588, 589, 590, 591, 608,
                                         547, 548)],
                "groups": C.get(660), "overlap": [a.get(716) for a in self.acts]}


OPS = {"top": "top", "topicon": "top_icon", "bottom": "bottom", "bottomend": "bottom_end", "step": "bottom_step",
       "plain": "windows_plain", "actor": "windows_actor", "partywin": "windows_party", "party": "party",
       "enemies": "enemies", "result": "result"}


def run(world: dict, case: dict) -> dict:
    """A program of ops on a world + case: the display list, a Java error, the final state."""
    m = BattleTextModel(world, case)
    err = None
    try:
        for op in case["ops"]:
            getattr(m, OPS[op[0]])(*op[1:])
    except (IndexError, MM.JavaNull, MM.JavaArithmetic, JavaNumberFormat):
        err = True
    st = m.state()
    if any(op[0] == "result" for op in case["ops"]):      # method_556 adds the items to the bag
        st["bag"] = [MM.sparse(list(m.J[1009])), MM.sparse(list(m.J[1010]))]
    return {"list": m.rec.calls, "err": bool(err), "state": st}


def synth_monsters(seed: int, n: int, null=()) -> list:
    """Monster names (``class_13.field_479``) from a seed; ``None`` where the jar's record is null."""
    g = random.Random(seed ^ 0x5EED)
    nul = set(null)
    return [None if k in nul else MM.rand_text(g, 1, 2) for k in range(n)]


_WORLDS: dict = globals().get("_WORLDS", {})


def replay(vec: dict, dims: Optional[dict] = None):
    import json
    dims = dims if dims is not None else vec["dims"]
    seed = vec["world"]
    if seed not in _WORLDS:
        if len(_WORLDS) > 8:
            _WORLDS.clear()
        w = MM.synth_world(seed, dims)
        w["monsters"] = synth_monsters(seed, dims["n_mon"], dims.get("null_mon", ()))
        _WORLDS[seed] = w
    got = json.loads(json.dumps(run(_WORLDS[seed], vec["case"])))
    return got == vec["expect"], got


__all__ = ["SCHEMA", "BattleTextModel", "run", "replay", "synth_monsters", "COLOURS"]
