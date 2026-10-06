"""Mobile battle UI -> the Android UI sheets (``sysimg0_0`` / ``sysimg1_0`` + ``sysanm.dat``).

The Mobile jar carries its battle UI as two paletted bitmaps (index 0 transparent), loaded by
``class_20`` into ``field_1033[0]`` / ``[1]``:

* ``icon_all.bmp`` (208 x 56) — item / status icons, cursors, the window corner ring;
* ``btl_system.bmp`` (80 x 72) — damage digits in four colours, the act cursor, the gauge
  frame, the status overlays (``btlanm.dat`` bank 6 entry 0 is drawn over it, ``class_16``
  c:6136).

Android redrew both into ``sysimg0_0`` / ``sysimg1_0`` (texture slots 1 / 2) and reads them
by rectangle: ``sysanm.dat`` is four ``MtxAnmData`` records — record 0 a sprite atlas
(``DrawIcon`` / ``DrawCursor`` / ``DrawWindowFrame`` take sprite ids), record 1 the act cursor
and damage popups, record 3 the status overlays (``DrawBtlStatusAnime``) — and some draws use
fixed rectangles (damage digits: ``(digit * 16, row, 15, 15)`` on ``sysimg1``,
``PlayDamageEfc``).

The port paints Mobile art into those rectangles, nearest neighbour at 2x where Android drew
the element at Mobile 2x size (digits, status icons, the window frame) and 1x where Android
kept the Mobile pixel size (the hand, the act cursor, the gauge frame) — the ``fit`` rule;
the Android layout, sizes and code stay as they are.  Two things need record edits:

* the **window frame** (``GameClass::DrawWindowFrame`` over record-0 sprites 20-27: four
  corners at natural size, four edges stretched).  Android's edges overlap its corners in the
  sheet; the Mobile frame's rounded corners do not tile that way, so the edges get strips of
  their own in free sheet space;
* the **status overlays**: record 3 is rebuilt from Mobile ``btlanm.dat`` bank 6 entry 0 (the
  same eleven animations), so they move and time like on Mobile (2x, 30 Hz).

Not ported: the window *body* and the gauge *fill* (``FillRect`` colours in code), and the
MISS / STUN popups (text per language; Mobile has only Japanese).
"""
from __future__ import annotations

import io
import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from ..effects.archive import AnmRecord
from ..mobile import effects as ME
from . import effects as PE

from .sources import JAR_FILES  # noqa: E402  (icon_all.bmp, btl_system.bmp)
SHEETS = {0: "sysimg0_0", 1: "sysimg1_0"}
GROUPS = ("numbers", "cursors", "status", "windows")
TICKS = PE.TICKS
STATUS_RECORD = 3
FRAME_FIRST = 20                       # DrawWindow's frame: record-0 sprites 20..27
EDGE_SLOTS = ((160, 64), (168, 64), (176, 64), (184, 64))   # free 8x8 blocks of sysimg0
#: Mobile window border lines, outermost first (class_20.field_877, drawn by method_989)
BORDER = ((180, 180, 180), (248, 248, 248), (120, 120, 120))


def jar_bitmap(raw: bytes) -> Image.Image:
    """A jar BMP as RGBA with palette index 0 transparent (``setTransparentIndex(0)``)."""
    im = Image.open(io.BytesIO(raw))
    idx = np.asarray(im)
    rgb = np.asarray(im.convert("RGB"))
    a = np.where(idx != 0, 255, 0).astype(np.uint8)
    return Image.fromarray(np.dstack([rgb, a]), "RGBA")


# ------------------------------------------------------------------------ sysanm.dat
class SysAnm:
    """``sysanm.dat``: i32 count, count + 1 offsets (the last = file size), records."""

    def __init__(self, raw: bytes):
        self.raw = bytes(raw)
        n = struct.unpack_from("<i", raw, 0)[0]
        self.offs = list(struct.unpack_from(f"<{n + 1}i", raw, 4))
        self.records: List[bytes] = [self.raw[self.offs[i]:self.offs[i + 1]] for i in range(n)]

    def record(self, i: int) -> AnmRecord:
        return AnmRecord.parse(self.records[i], 0, len(self.records[i]))

    def replace(self, i: int, data: bytes):
        self.records[i] = bytes(data)

    def to_bytes(self) -> bytes:
        n = len(self.records)
        pos = 4 * (n + 2)
        offs, body = [], b""
        for r in self.records:
            offs.append(pos + len(body))
            body += r + bytes(-len(r) % 4)
        offs.append(pos + len(body))
        return struct.pack(f"<i{n + 1}i", n, *offs) + body


# ------------------------------------------------------------------------- pieces
@dataclass
class Piece:
    """Mobile art for one Android rectangle."""
    group: str
    label: str
    sheet: int                               # 0 = sysimg0, 1 = sysimg1
    clip: Tuple[int, int, int, int]          # the Android rectangle (cleared, then painted)
    src: Tuple[str, int, int, int, int]      # jar bitmap, x, y, w, h
    scale: int = 2
    at: Optional[Tuple[int, int]] = None     # where the scaled art goes (None: centred in clip)
    sprite: Optional[Tuple[int, int]] = None  # (sysanm record, sprite) whose rectangle becomes clip


def pieces() -> List[Piece]:
    out: List[Piece] = []
    # damage / heal digits: white, green, magenta, cyan rows; PlayDamageEfc draws
    # (digit * 16, row * 16, 15, 15) of sysimg1
    for r, name in enumerate(("white", "green", "magenta", "cyan")):
        for d in range(10):
            out.append(Piece("numbers", f"digit {d} {name}", 1, (16 * d, 16 * r, 16, 16),
                             ("btl_system.bmp", 8 * d, 16 + 8 * r, 8, 8), 2, (16 * d, 16 * r)))
    # the hand: record-0 sprite 0 (DrawCursor, the battle target cursor too).  Mobile's is
    # 16 x 16, Android's cell 30 x 30: the sprite grows to 32 x 32 over free sheet space
    out.append(Piece("cursors", "hand", 0, (160, 112, 32, 32), ("icon_all.bmp", 8, 40, 16, 16), 2, (160, 112),
                     (0, 0)))
    # the act cursor over the acting member: record-1 animation 1, sprites 4-6 (Android kept
    # Mobile's pixel size)
    for k, (x, u) in enumerate(((0, 164), (24, 196), (48, 228))):
        out.append(Piece("cursors", f"act cursor {k}", 1, (u, 1, 24, 14), ("btl_system.bmp", x, 56, 24, 8), 1))
    # status icons: record-0 sprites 112..130 (buffs, DrawPlayerMagicStatusIcon) ...
    buffs = [(16 * i, 97, 8 * i, 24) for i in range(14)]
    buffs += [(224, 97, 104, 32), (240, 97, 112, 32), (0, 113, 120, 32), (16, 113, 128, 32), (32, 113, 136, 32)]
    for k, (u, v, sx, sy) in enumerate(buffs):
        out.append(Piece("status", f"status icon {112 + k}", 0, (u, v, 15, 14), ("icon_all.bmp", sx, sy, 8, 8), 2, (u, v)))
    # ... and 52..57 (ailments: poison, blind, silence, mini, toad, stone)
    for k in range(6):
        out.append(Piece("status", f"ailment icon {52 + k}", 0, (1 + 16 * k, 1, 15, 15),
                         ("icon_all.bmp", 8 * k, 0, 8, 8), 2, (16 * k, 0)))
    # the battle gauge frame: record-0 sprite 136 (the fill is FillRect in code)
    out.append(Piece("windows", "gauge frame", 0, (106, 115, 52, 10), ("btl_system.bmp", 0, 64, 48, 7), 1))
    # the window frame corners: record-0 sprites 20..23 (the Mobile corner ring, 2x)
    for k, (u, v, sx, sy) in enumerate(((0, 80, 0, 40), (8, 80, 4, 40), (0, 88, 0, 44), (8, 88, 4, 44))):
        out.append(Piece("windows", f"window corner {k}", 0, (u, v, 8, 8), ("icon_all.bmp", sx, sy, 4, 4), 2, (u, v)))
    return out


def edge_strips() -> Dict[str, Image.Image]:
    """The window edges at 2x (8 x 8, the far side transparent), as ``method_989`` draws
    them: three lines, outermost first on the top / left, last on the bottom / right."""
    out = {}
    for name in ("top", "bottom", "left", "right"):
        a = np.zeros((8, 8, 4), np.uint8)
        for i, c in enumerate(BORDER):
            k = 2 * i if name in ("top", "left") else 2 + 2 * i
            if name in ("top", "bottom"):
                a[k:k + 2, :, :3] = c
                a[k:k + 2, :, 3] = 255
            else:
                a[:, k:k + 2, :3] = c
                a[:, k:k + 2, 3] = 255
        out[name] = Image.fromarray(a, "RGBA")
    return out


# ----------------------------------------------------------------------- painting
def _clear(sheet: Image.Image, rect):
    x, y, w, h = rect
    sheet.paste(Image.new("RGBA", (w, h), (0, 0, 0, 0)), (x, y))


def _paint(sheet: Image.Image, art: Image.Image, at, clip):
    """Opaque pixels of ``art`` at ``at``, inside ``clip`` only."""
    cx, cy, cw, ch = clip
    x0, y0 = max(at[0], cx), max(at[1], cy)
    x1, y1 = min(at[0] + art.width, cx + cw), min(at[1] + art.height, cy + ch)
    if x1 <= x0 or y1 <= y0:
        return
    part = art.crop((x0 - at[0], y0 - at[1], x1 - at[0], y1 - at[1]))
    sheet.paste(part, (x0, y0), part)


def _art(bitmaps, src, scale) -> Image.Image:
    name, x, y, w, h = src
    im = bitmaps[name].crop((x, y, x + w, y + h))
    return im.resize((w * scale, h * scale), Image.NEAREST) if scale != 1 else im


def place(p: Piece, bitmaps) -> Tuple[Image.Image, Tuple[int, int]]:
    art = _art(bitmaps, p.src, p.scale)
    if p.at is not None:
        return art, p.at
    x, y, w, h = p.clip
    return art, (x + (w - art.width) // 2, y + (h - art.height) // 2)


# ------------------------------------------------------------------ status overlays
def _shelf_pack(sizes: List[Tuple[int, int]], regions) -> List[Tuple[int, int]]:
    """Positions for ``sizes`` (w, h) inside ``regions`` (x, y, w, h), tallest first."""
    order = sorted(range(len(sizes)), key=lambda i: (-sizes[i][1], -sizes[i][0]))
    pos: List[Optional[Tuple[int, int]]] = [None] * len(sizes)
    shelves = []                                   # [region index, y, height, next x]
    for i in order:
        w, h = sizes[i]
        for s in shelves:
            rx, ry, rw, rh = regions[s[0]]
            if h <= s[2] and s[3] + w <= rx + rw:
                pos[i] = (s[3], s[1])
                s[3] += w
                break
        else:
            for ri, (rx, ry, rw, rh) in enumerate(regions):
                used = sum(s[2] for s in shelves if s[0] == ri)
                if used + h <= rh and w <= rw:
                    shelves.append([ri, ry + used, h, rx + w])
                    pos[i] = (rx, ry + used)
                    break
            else:
                raise ValueError(f"no room for a {w} x {h} status sprite in sysimg1")
    return pos


#: sysimg1 space the status overlays may use once their Android sprites are gone
STATUS_REGIONS = ((0, 64, 256, 32), (160, 16, 96, 48))


def status_record(btlanm: bytes, bitmap: Image.Image, sheet: Image.Image, android: AnmRecord,
                  notes: List[str]) -> AnmRecord:
    """Mobile ``btlanm.dat`` bank 6 entry 0 at 2x as ``sysanm.dat`` record 3, its sprites
    painted into ``sheet`` (sysimg1) where Android's status sprites were."""
    b = ME._u32(btlanm, 6 << 2)
    pic = ME.Picture()
    pic.load(btlanm, b + ME._u32(btlanm, b))
    d = pic.data
    for s in android.sprites:                              # Android's status sprites go
        _clear(sheet, (s[1], s[2], s[3], s[4]))
    for rx, ry, rw, rh in STATUS_REGIONS:
        _clear(sheet, (rx, ry, rw, rh))
    sprites = []
    for s in range(pic.n_sprites):
        r = pic.o_spr + 1 + (s * 5 if pic.n_images > 1 else s << 2)
        sprites.append((d[r], d[r + 1], d[r + 2], d[r + 3]))
    pos = _shelf_pack([(2 * w, 2 * h) for _x, _y, w, h in sprites], STATUS_REGIONS)
    rec = AnmRecord(n_anims=pic.n_anims, bindings=list(android.bindings[:1]) or [(0, 1)])
    for (sx, sy, w, h), (u, v) in zip(sprites, pos):
        rec.sprites.append([0, u, v, 2 * w, 2 * h])
        art = bitmap.crop((sx, sy, sx + w, sy + h)).resize((2 * w, 2 * h), Image.NEAREST)
        sheet.paste(art, (u, v), art)
    for a in range(pic.n_anims):
        n, starts, lf, lt = PE._anim_timeline(d, pic.o_anm, a)
        pa = pic.o_anm + ME._s16(d, pic.o_anm + 1 + (a << 1))
        first_key = len(rec.keys)
        for f in range(n):
            pf = pa + ME._s16(d, pa + 3 + (f << 1))
            first_part = len(rec.parts)
            for kind, what, x, y, attr, alpha in PE._parts(d, pf):
                if kind != 0:
                    notes.append(f"status animation {a}: a fill part is not converted")
                    continue
                rec.parts.append([what, 2 * x, 2 * y, 1, 1, PE.ORIENT[attr & 7],
                                  bytes((alpha, 255, 255, 255)), 0.0])
            rec.keys.append([TICKS * d[pf], len(rec.parts) - first_part, first_part])
        loops = []
        if lt - lf > 0:                            # method_840: from loop_to back to loop_from
            loops.append([TICKS * starts[lf], TICKS * starts[min(lt + 1, n)], 0])
        rec.anims.append([n, first_key, len(loops), len(rec.loops)])
        rec.loops += loops
    return rec


# --------------------------------------------------------------------------- port
@dataclass
class UIPortResult:
    sheets: Dict[str, Image.Image]                 # stem -> new sheet (only the changed ones)
    sysanm: Optional[bytes]                        # the new sysanm.dat, or None
    pieces: List[Piece] = field(default_factory=list)
    status: Optional[AnmRecord] = None
    notes: List[str] = field(default_factory=list)


def port_battle_ui(jar: Dict[str, bytes], sheets: Dict[int, Image.Image], sysanm_raw: bytes,
                   btlanm: Optional[bytes] = None, groups=GROUPS) -> UIPortResult:
    """Paint the Mobile UI into copies of the Android sheets (``sheets[0]`` / ``[1]``)."""
    groups = set(groups)
    missing = [n for n in JAR_FILES if n not in jar]
    if missing:
        raise LookupError(f"the Mobile jar has no {', '.join(missing)}")
    bitmaps = {n: jar_bitmap(jar[n]) for n in JAR_FILES}
    out = {k: sheets[k].convert("RGBA").copy() for k in sheets}
    sa = SysAnm(sysanm_raw)
    notes: List[str] = []
    done: List[Piece] = []
    changed = set()
    sa_changed = False
    edits: Dict[int, AnmRecord] = {}
    for p in pieces():
        if p.group not in groups or p.sheet not in out:
            continue
        art, at = place(p, bitmaps)
        _clear(out[p.sheet], p.clip)
        _paint(out[p.sheet], art, at, p.clip)
        if p.sprite is not None:
            ri, si = p.sprite
            rec = edits.setdefault(ri, sa.record(ri))
            rec.sprites[si] = [rec.sprites[si][0], *p.clip]
        done.append(p)
        changed.add(p.sheet)
    for ri, rec in edits.items():
        sa.replace(ri, rec.build())
        sa_changed = True
    if "windows" in groups and 0 in out:
        rec0 = sa.record(0)
        for (u, v), (name, im), sid in zip(EDGE_SLOTS, edge_strips().items(), range(FRAME_FIRST + 4, FRAME_FIRST + 8)):
            _clear(out[0], (u, v, 8, 8))
            out[0].paste(im, (u, v), im)
            rec0.sprites[sid] = [rec0.sprites[sid][0], u, v, 8, 8]
        sa.replace(0, rec0.build())
        sa_changed = True
        changed.add(0)
        notes.append("window body colours and gauge fill are drawn by code (Android's stay)")
    status = None
    if "status" in groups and 1 in out:
        if btlanm is None:
            notes.append("status overlays need a chapter's btlanm.dat; not ported")
        else:
            status = status_record(btlanm, bitmaps["btl_system.bmp"], out[1], sa.record(STATUS_RECORD), notes)
            sa.replace(STATUS_RECORD, status.build())
            sa_changed = True
            changed.add(1)
    if "numbers" in groups:
        notes.append("MISS / STUN popups stay Android's (text per language; Mobile has Japanese only)")
    return UIPortResult({SHEETS[k]: out[k] for k in sorted(changed)}, sa.to_bytes() if sa_changed else None,
                        done, status, sorted(set(notes)))


# ------------------------------------------------------------------------ previews
def sheet_preview(original: Image.Image, ported: Image.Image, scale: int = 2) -> Image.Image:
    """Android original | ported, side by side on a dark checker."""
    w, h = original.width * scale, original.height * scale
    can = Image.new("RGBA", (2 * w + 12, h), (40, 40, 52, 255))
    tile = Image.new("RGBA", (16, 16), (52, 52, 66, 255))
    for x in range(0, can.width, 32):
        for y in range(0, can.height, 32):
            can.paste(tile, (x, y))
            can.paste(tile, (x + 16, y + 16))
    for i, im in enumerate((original, ported)):
        big = im.convert("RGBA").resize((w, h), Image.NEAREST)
        can.alpha_composite(big, (i * (w + 12), 0))
    return can


def status_frames(btlanm: bytes, bitmap: Image.Image, rec: AnmRecord, sheet: Image.Image, anim: int,
                  frames: int, size=(96, 96), bg=(0, 0, 0)):
    """Mobile (jar-exact drawing, 2x) and converted (FFOracle's Android animation model) frames
    of status overlay ``anim``, both centred on the anchor: ``[(mobile, android), ...]``."""
    from ..effects.anime import AnimeData
    from ..effects import render as R
    b = ME._u32(btlanm, 6 << 2)
    tex = np.asarray(sheet.convert("RGBA"), np.float32) / 255.0
    ad = AnimeData(rec.build(), 0)
    out = []
    pic = ME.Picture()
    pic.load(btlanm, b + ME._u32(btlanm, b))
    pic.slots = [0]
    pic.play(anim)
    W, H = size
    for k in range(frames):
        pic.tick()                      # the battle updates (method_840), then draws
        cv = ME.Canvas(W // 2, H // 2, tuple(bg))
        pic.x, pic.y = W // 4, H // 4
        ME.draw_picture(cv, pic, lambda _s: bitmap)
        mob = cv.image().resize((W, H), Image.NEAREST)
        ac = R.Canvas(W, H, tuple(c / 255.0 for c in bg))
        ac.translate(W // 2, H // 2)
        for p in ad.draw(anim, TICKS * k):
            ac.push()
            ac.translate(p.x, p.y)
            r, g, b_, a_ = p.rgba
            ac.image(tex, 0, 0, p.w, p.h, p.u, p.v, p.w, p.h, p.orient, (r << 24) | (g << 16) | (b_ << 8) | a_, 9)
            ac.pop()
        out.append((mob, ac.to_image()))
    return out


def android_window(sheet0: Image.Image, rec0: AnmRecord, w: int, h: int, first: int = FRAME_FIRST,
                   body: bool = True) -> Image.Image:
    """``GameClass::DrawWindow``: the code's two-part gradient body, then
    ``DrawWindowFrame`` — corners at natural size, edges stretched (nearest)."""
    can = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if body:
        a = np.zeros((h, w, 4), np.float32)
        half = h >> 1
        top, mid, bot = np.array((0x3f, 0x45, 0x86)), np.array((0x2a, 0x2b, 0x66)), np.array((0x4b, 0x4e, 0x7a))
        for y in range(1, half - 1):
            t = (y - 1) / max(1, half - 3)
            a[y, 1:w - 1, :3] = top + (mid - top) * t
            a[y, 1:w - 1, 3] = 255
        for y in range(half - 1, min(h, 2 * half - 1)):
            t = (y - half + 1) / max(1, half - 1)
            a[y, 1:w - 1, :3] = mid + (bot - mid) * t
            a[y, 1:w - 1, 3] = 255
        can = Image.fromarray(a.astype(np.uint8), "RGBA")
    sp = [rec0.sprites[first + k] for k in range(8)]

    def piece(s, x, y, dw, dh):
        if dw <= 0 or dh <= 0:
            return
        im = sheet0.crop((s[1], s[2], s[1] + s[3], s[2] + s[4])).resize((dw, dh), Image.NEAREST)
        can.alpha_composite(im, (x, y))
    piece(sp[4], sp[0][3], 0, w - (sp[0][3] + sp[1][3]), sp[4][4])
    piece(sp[5], sp[2][3], h - sp[5][4], w - (sp[0][3] + sp[1][3]), sp[5][4])
    piece(sp[6], 0, sp[0][4], sp[6][3], h - (sp[0][4] + sp[2][4]))
    piece(sp[7], w - sp[7][3], sp[1][4], sp[7][3], h - (sp[0][4] + sp[2][4]))
    piece(sp[0], 0, 0, sp[0][3], sp[0][4])
    piece(sp[1], w - sp[1][3], 0, sp[1][3], sp[1][4])
    piece(sp[2], 0, h - sp[2][4], sp[2][3], sp[2][4])
    piece(sp[3], w - sp[3][3], h - sp[3][4], sp[3][3], sp[3][4])
    return can


def mobile_window(icon_all: Image.Image, w: int, h: int) -> Image.Image:
    """``class_20.method_989`` at 1x: eight gradient bands, three border lines, the corner
    ring quadrants of ``icon_all.bmp``."""
    a = np.zeros((h, w, 4), np.uint8)
    for k in range(8):
        c = (56 - k * 40 // 7, 56 - k * 40 // 7, 160 - k * 72 // 7)
        y0 = 3 + (h - 6) * k // 8
        hh = (h - 6 + 7) // 8
        a[y0:y0 + hh, 3:w - 3, :3] = c
        a[y0:y0 + hh, 3:w - 3, 3] = 255
    for i, c in enumerate(BORDER):
        a[i, 3:w - 2, :3] = c
        a[h - 3 + i, 3:w - 2, :3] = c
        a[3:h - 2, i, :3] = c
        a[3:h - 2, w - 3 + i, :3] = c
        a[i, 3:w - 2, 3] = a[h - 3 + i, 3:w - 2, 3] = a[3:h - 2, i, 3] = a[3:h - 2, w - 3 + i, 3] = 255
    can = Image.fromarray(a, "RGBA")
    for (sx, sy), (dx, dy) in (((0, 40), (0, 0)), ((4, 40), (w - 4, 0)), ((0, 44), (0, h - 4)), ((4, 44), (w - 4, h - 4))):
        q = icon_all.crop((sx, sy, sx + 4, sy + 4))
        can.paste(q, (dx, dy), q)
    return can
