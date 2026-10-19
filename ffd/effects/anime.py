"""``MtxAnmData`` — one animation record of ``btlanm_sp.dat`` / ``field_anm.dat`` and what its
``Draw`` emits for (animation id, time).

Reference model of ``MtxAnmData::SetData``, ``CalcLoopFrame``, ``CalcFrameIndex``, ``Draw``,
``GetAnimeRect``, ``GetUVDataSize``, ``DrawUVData`` / ``DrawUVDataEx`` and of the controller
``MtxAnmCtrl`` (``SetAnimeData``, ``SetAnimeID``, ``Exec``, ``Draw``) — HIGH: ARM,
``tools/anm_oracle.py`` (``draw_ops`` and the ``ctrl_*`` functions emit the exact graphics calls;
:meth:`AnimeData.draw` is the parts-only view the effect player renders).

Playback (spec ``docs/formats/animations.md`` "Playback"):

* the controller's time (+0x88, f32) grows by its step (+0x94) per ``Exec`` while it runs
  (+0x1a); ``Draw`` plays animation +0x8c (or +0x84 when that is negative) at ``(int)time``;
* **loops**: each of the animation's loops in order, while the frame has reached its start:
  a loop with end > start whose limit is < 1 or ≥ the frame wraps the frame into
  [start, end); time keeps growing, so a limited loop releases once the frame passes the limit;
* **key**: durations are subtracted in order; the first key where the frame goes negative,
  else the last (an animation never ends, it holds its last key);
* **parts** of the key: sprite index in [0, sprite count), its image in [0, image count] — one
  more than there are images: the controller's texture list has exactly *count* entries, so
  image = count reads past it — and a non-null texture; each part draws
  ``Translate(x, y) · RotateRad(rot · 0.017453292) · DrawImageEx(0, 0, w, h, u, v, w, h,
  orientation, colour, anchor 9)``; colour = the part's (stored A, B, G, R) times the draw
  colour (per channel a·b / 255, floor) unless that is 0xffffffff; half-texel records (+0x14)
  draw u, v + 0.5 and w, h − 1 of the texture.

Record layout (six section offsets from the record start):

====  =========================================================================
 0    header: u32 animation count, i16 sprite count, i16 image count, then
      image count × (i16 group, i16 entry) texture bindings
 1    sprites, 10 B: image index, u, v, w, h (i16)
 2    animations, 16 B: key count, first key, loop count, first loop (i32)
 3    loops, 6 B: start, end, limit (i16)
 4    keys, 8 B: duration (i16), part count (i16), first part (i32)
 5    parts, 20 B: sprite (i16), x, y (i16), two unread i16 (retail 1, 1), orientation (i16
      @+0xa, DrawImageEx flags), colour (4 B @+0xc stored A, B, G, R), rotation (f32 @+0x10,
      degrees, about +z)
====  =========================================================================
"""
from __future__ import annotations

import struct
from dataclasses import dataclass


@dataclass
class SpriteDraw:
    """One part: translate(x, y) · rotate(rot°) · DrawImageEx(image, 0, 0, w, h, u, v, w, h,
    orientation, rgba, anchor 9)."""
    image: int
    u: int
    v: int
    w: int
    h: int
    x: int
    y: int
    rot: float
    orient: int
    rgba: tuple      # (r, g, b, a) 0..255


class AnimeData:
    def __init__(self, raw: bytes, base: int = 0):
        self.raw, self.base = raw, base
        self.half_texel = False             # MtxAnmData +0x14
        sec = struct.unpack_from('<6i', raw, base)
        self.sec = sec
        s0 = base + sec[0]
        self.n_anims, self.n_sprites, self.n_images = struct.unpack_from('<Ihh', raw, s0)
        self.bindings = [struct.unpack_from('<hh', raw, s0 + 8 + 4 * i) for i in range(self.n_images)]

    @classmethod
    def from_archive(cls, raw: bytes, bank: int, entry: int):
        b = struct.unpack_from('<i', raw, 4 + 4 * bank)[0]
        e = b + struct.unpack_from('<i', raw, b + 4 + 4 * entry)[0]
        return cls(raw, e)

    def _u(self, sec, stride, i, fmt):
        return struct.unpack_from(fmt, self.raw, self.base + self.sec[sec] + stride * i)

    def anim(self, a):
        return self._u(2, 16, a, '<4i')

    def loop_frame(self, a: int, f: int) -> int:
        """``CalcLoopFrame`` (the loops applied in order)."""
        return _loop(self, a, f)

    def key_index(self, a: int, f: int) -> int:
        nk, fk, _nl, _fl = self.anim(a)
        if nk < 2:
            return 0
        for i in range(nk - 1):
            f -= self._u(4, 8, fk + i, '<hhi')[0]
            if f < 0:
                return i
        return nk - 1

    def total_duration(self, a: int) -> int:
        nk, fk, _nl, _fl = self.anim(a)
        return sum(self._u(4, 8, fk + i, '<hhi')[0] for i in range(nk))

    def draw(self, a: int, frame: int, color: tuple = None) -> list:
        """``MtxAnmData::Draw(anime a, time frame)`` → the parts it draws, in order, every texture
        present (the effect player's view of :func:`draw_ops`). The caller applies the record-level
        translate + ``Flip``; ``color`` (r, g, b, a) multiplies each part."""
        return [SpriteDraw(img, u, v, w, h, x, y, rot, orient,
                           mul_rgba(rgba, color) if color is not None else rgba)
                for img, u, v, w, h, x, y, rot, orient, rgba in _parts(self, a, frame)]


def mul_rgba(a: tuple, b: tuple) -> tuple:
    """``color4b::Mul`` — per channel a·b / 255, rounded down (ARM)."""
    return tuple(min(255, x * y // 255) for x, y in zip(a, b))


# ============================================================ exact graphics calls (ARM) ===
DEG = 0.017453292
#: GetAnimeRect's starting bounds: min = f32 0x7f7fffee (the literal 3.40282e+38), max = −inf
RECT_MIN0 = struct.unpack('<f', struct.pack('<I', 0x7f7fffee))[0]
RECT_MAX0 = float('-inf')


def f32(v: float) -> float:
    return struct.unpack('<f', struct.pack('<f', v))[0]


def fx(v: float) -> str:
    """A float as the f32 bit pattern (hex), the form the vectors compare."""
    return struct.pack('<f', v).hex()


def _rgba_u32(c) -> int:
    r, g, b, a = c
    return r << 24 | g << 16 | b << 8 | a


def _u32_rgba(v: int) -> tuple:
    v &= 0xffffffff
    return (v >> 24, v >> 16 & 0xff, v >> 8 & 0xff, v & 0xff)


class Gfx:
    """The MtxGraphics3D calls, logged as lists (floats as f32 hex)."""

    def __init__(self):
        self.ops = []

    def push(self):
        self.ops.append(['Push'])

    def pop(self):
        self.ops.append(['Pop'])

    def translate(self, x, y, z):
        self.ops.append(['Translate', fx(x), fx(y), fx(z)])

    def flip(self, n):
        self.ops.append(['Flip', _s32(n)])

    def rotate(self, rad):
        self.ops.append(['RotateRad', fx(rad)])

    def scale(self, x, y, z, w):
        self.ops.append(['Scale', fx(x), fx(y), fx(z), fx(w)])

    def image(self, floats, tex, orient, rgba, anchor):
        self.ops.append(['DrawImageEx'] + [fx(v) for v in floats] +
                        [tex, _s32(orient), rgba & 0xffffffff, _s32(anchor)])


def _s32(v):
    v &= 0xffffffff
    return v - (1 << 32) if v & 0x80000000 else v


def _loop(ad: 'AnimeData', a: int, f: int) -> int:
    _nk, _fk, nl, fl = ad.anim(a)
    for i in range(nl):
        start, end, limit = ad._u(3, 6, fl + i, '<3h')
        if f < start:
            break
        ln = end - start
        if ln != 0 and start <= end and (limit < 1 or f <= limit):
            f = (f - start) % ln + start          # f ≥ start and ln > 0 here: C division = floor
    return _s32(f)


def calc_loop_frame(ad: 'AnimeData', a: int, f: int) -> int:
    """``MtxAnmData::CalcLoopFrame(a, frame)`` (a is not range-checked)."""
    return _loop(ad, a, f)


def calc_frame_index(ad: 'AnimeData', a: int, f: int) -> int:
    """``MtxAnmData::CalcFrameIndex(a, frame)``: the key index."""
    return ad.key_index(a, f)


def _parts(ad: 'AnimeData', a: int, frame: int):
    """The drawable parts of animation *a* at *frame*: (image, u, v, w, h, x, y, rotation,
    orientation, stored colour as r, g, b, a); none for an animation index out of range."""
    if not 0 <= a < ad.n_anims:
        return
    f = _loop(ad, a, frame)
    _nk, fk, _nl, _fl = ad.anim(a)
    k = ad.key_index(a, f)
    _dur, nparts, first = ad._u(4, 8, fk + k, '<hhi')
    for p in range(max(0, nparts)):
        spr, x, y, _u6, _u8, orient, col, rot = ad._u(5, 20, first + p, '<hhhhhh4sf')
        if not 0 <= spr < ad.n_sprites:
            continue
        img, u, v, w, h = ad._u(1, 10, spr, '<5h')
        if not 0 <= img <= ad.n_images:          # ≤: one past the bindings
            continue
        yield img, u, v, w, h, x, y, rot, orient, (col[3], col[2], col[1], col[0])


def draw_ops(ad: 'AnimeData', gfx: Gfx, textures, a: int, frame: int, pos=(0.0, 0.0, 0.0),
             flip: int = 0, colour: int = 0xffffffff, half_texel: bool = False) -> None:
    """``MtxAnmData::Draw(gfx, textures, a, frame, pos, flip, colour)``.  ``textures[i]`` = a
    texture id or None, for i in 0..image count (one entry past the bindings)."""
    if not 0 <= a < ad.n_anims:
        return
    gfx.push()
    gfx.translate(*pos)
    gfx.flip(flip)
    want = _u32_rgba(colour)
    for img, u, v, w, h, x, y, rot, orient, rgba in _parts(ad, a, frame):
        tex = textures[img] if img < len(textures) else None
        if tex is None:
            continue
        if colour & 0xffffffff != 0xffffffff:
            rgba = mul_rgba(rgba, want)
        gfx.push()
        gfx.translate(float(x), float(y), 0.0)
        gfx.rotate(f32(f32(rot) * f32(DEG)))
        if half_texel:
            floats = (0.0, 0.0, w, h, u + 0.5, v + 0.5, w - 1.0, h - 1.0)
        else:
            floats = (0.0, 0.0, w, h, u, v, w, h)
        gfx.image(floats, tex, orient, _rgba_u32(rgba), 9)
        gfx.pop()
    gfx.pop()


def anime_rect(ad: 'AnimeData', a: int):
    """``MtxAnmData::GetAnimeRect(a)`` → (x, y, w, h): the bounding box of every key's drawable
    parts (sprite and image index in range; textures are not looked at).  An animation without
    such parts gives (0x7f7fffee, same, −inf, −inf)."""
    if not 0 <= a < ad.n_anims:
        return None
    nk, fk, _nl, _fl = ad.anim(a)
    x0 = y0 = RECT_MIN0
    x1 = y1 = RECT_MAX0
    for k in range(nk):
        _d, nparts, first = ad._u(4, 8, fk + k, '<hhi')
        for p in range(max(0, nparts)):
            spr, x, y = ad._u(5, 20, first + p, '<hhh')
            if not 0 <= spr < ad.n_sprites:
                continue
            img, _u, _v, w, h = ad._u(1, 10, spr, '<5h')
            if not 0 <= img <= ad.n_images:
                continue
            x0, y0 = min(x0, float(x)), min(y0, float(y))
            x1, y1 = max(x1, float(w + x)), max(y1, float(h + y))
    return x0, y0, f32(x1 - x0), f32(y1 - y0)


def uv_data_size(ad: 'AnimeData', spr: int):
    """``MtxAnmData::GetUVDataSize(sprite)`` → (u, v, w, h), or None (outputs untouched)."""
    if not 0 <= spr < ad.n_sprites:
        return None
    return ad._u(1, 10, spr, '<5h')[1:]


def draw_uv_data(ad: 'AnimeData', gfx: Gfx, textures, spr: int, pos, anchor: int, orient: int,
                 rgba: int) -> None:
    """``MtxAnmData::DrawUVData(gfx, textures, sprite, pos, anchor, orientation, colour)``: one
    sprite at its own size (the image index is not range-checked)."""
    if not 0 <= spr < ad.n_sprites:
        return
    img, u, v, w, h = ad._u(1, 10, spr, '<5h')
    tex = textures[img] if 0 <= img < len(textures) else None
    if tex is None:
        return
    gfx.push()
    gfx.translate(*pos)
    gfx.image((0.0, 0.0, w, h, u, v, w, h), tex, orient, rgba, anchor)
    gfx.pop()


def draw_uv_data_ex(ad: 'AnimeData', gfx: Gfx, textures, spr: int, x: int, y: int, w: int,
                    h: int, anchor: int, orient: int, rgba: int) -> None:
    """``MtxAnmData::DrawUVDataEx``: one sprite stretched to w × h at (x, y)."""
    if not 0 <= spr < ad.n_sprites:
        return
    img, u, v, sw, sh = ad._u(1, 10, spr, '<5h')
    tex = textures[img] if 0 <= img < len(textures) else None
    if tex is None:
        return
    gfx.push()
    gfx.translate(float(x), float(y), 0.0)
    gfx.image((0.0, 0.0, float(w), float(h), u, v, sw, sh), tex, orient, rgba, anchor)
    gfx.pop()


# ------------------------------------------------------------------ MtxAnmCtrl ---
CTRL_SIZE = 0xf0
C_RUN, C_VISIBLE, C_MODE = 0x1a, 0x1e, 0x20
C_TEX, C_NTEX = 0x28, 0x30
C_UV, C_WH = 0x38, 0x40
C_POS, C_OFS, C_FLIP, C_COLOUR = 0x48, 0x54, 0x60, 0x64
C_SCALE2, C_ROT, C_SCALE1 = 0x68, 0x74, 0x78
C_ANIM, C_TIME, C_OVERRIDE, C_STEP = 0x84, 0x88, 0x8c, 0x94
C_DATA = 0xa0


def ctrl_exec(c: bytearray) -> None:
    """``MtxAnmCtrl::Exec``: time += step while +0x1a is set."""
    if c[C_RUN]:
        t, step = struct.unpack_from('<ff', c, C_TIME)[0], struct.unpack_from('<f', c, C_STEP)[0]
        struct.pack_into('<f', c, C_TIME, f32(t + step))


def ctrl_set_anime_id(c: bytearray, anim: int) -> None:
    """``MtxAnmCtrl::SetAnimeID``: id, time 0."""
    struct.pack_into('<iI', c, C_ANIM, anim, 0)


def _fs(c, off, n):
    return struct.unpack_from(f'<{n}f', c, off)


def ctrl_draw(c: bytes, ad: 'AnimeData', gfx: Gfx, textures, single=None) -> None:
    """``MtxAnmCtrl::Draw(gfx)``.  *ad* = the controller's record (mode 0), *single* = the texture
    id of its first list entry when that texture exists (mode 1)."""
    if not c[C_VISIBLE]:
        return
    px, py, _pz = _fs(c, C_POS, 3)
    ox, oy, _oz = _fs(c, C_OFS, 3)
    gfx.push()
    gfx.translate(f32(px + ox), f32(py + oy), 0.0)
    gfx.flip(struct.unpack_from('<i', c, C_FLIP)[0])
    gfx.rotate(f32(_fs(c, C_ROT, 1)[0] * f32(DEG)))
    gfx.scale(*_fs(c, C_SCALE1, 3), 1.0)
    gfx.scale(*_fs(c, C_SCALE2, 3), 1.0)
    colour = struct.unpack_from('<I', c, C_COLOUR)[0]
    if c[C_MODE] == 0:
        if ad is not None:
            anim = struct.unpack_from('<i', c, C_OVERRIDE)[0]
            if anim < 0:
                anim = struct.unpack_from('<i', c, C_ANIM)[0]
            t = _fs(c, C_TIME, 1)[0]
            frame = 0 if t != t else max(-(1 << 31), min((1 << 31) - 1, int(t)))
            draw_ops(ad, gfx, textures, anim, frame, (0.0, 0.0, 0.0), 0, colour,
                     bool(c[C_DATA + 0x14]))
    elif c[C_MODE] == 1 and single is not None:
        u, v = _fs(c, C_UV, 2)
        w, h = _fs(c, C_WH, 2)
        gfx.image((f32(w * -0.5), f32(h * -0.5), w, h, u, v, w, h), single, 0, colour, 9)
    gfx.pop()


def ctrl_set_anime_data(c: bytearray, rec: bytes, pad: int, present: bool = True) -> list:
    """``MtxAnmCtrl::SetAnimeData(base, offset)`` on controller bytes whose texture list
    (+0x28) is null; record pointers are stored as offsets from *base* (−1 = null).  Returns
    the calls (``_MALLOC`` of the texture list)."""
    calls = []
    q = struct.pack_into
    q('<Q', c, 0x28, 0)
    q('<I', c, 0x30, 0)
    q('<I', c, 0x1a, 0x101)
    q('<H', c, 0x1e, 1)
    c[0x20] = 1
    q('<Q', c, 0x70, 0x3f800000)
    q('<Q', c, 0x68, 0x3f8000003f800000)
    q('<ff', c, 0x78, 1.0, 1.0)
    c[0x34] = 0
    for off in (0x48, 0x50, 0x58):
        q('<Q', c, off, 0)
    q('<Q', c, 0x60, 0xffffffff00000000)
    q('<Q', c, 0x80, 0x3f800000)
    q('<Q', c, 0x88, 0xffffffff00000000)
    q('<Q', c, 0xad, 0)
    q('<Q', c, 0x90, 0x3f800000bf800000)
    q('<Q', c, 0xa0, 0)
    q('<Q', c, 0xa8, 0)
    q('<I', c, 0x98, 0)
    for off in (0xe8, 0xc0, 0xb8, 0xd0, 0xc8, 0xe0, 0xd8):
        q('<Q', c, off, 0)
    rel = {off: -1 for off in (0xa0, 0xb8, 0xc0, 0xc8, 0xd0, 0xd8, 0xe0)}
    if present:
        sec = struct.unpack_from('<6i', rec, 0)
        na, ns, ni = struct.unpack_from('<Ihh', rec, sec[0])
        c[0x20] = 0
        rel[0xa0] = pad
        q('<I', c, 0xa8, na)
        q('<ii', c, 0xac, ns, ni)
        rel[0xb8] = pad + sec[0] + 8
        for k, off in enumerate((0xc0, 0xc8, 0xd0, 0xd8, 0xe0)):
            rel[off] = pad + sec[k + 1]
        calls.append(['_MALLOC', _s32(ni << 3)])
        q('<Q', c, 0x28, 1)
        q('<i', c, 0x30, ni)
    for off, v in rel.items():
        q('<q', c, off, v)
    return calls


SCHEMA = 'fforacle.anm.playback/1'
FAMILIES = ('loop', 'index', 'draw', 'rect', 'uvsize', 'uvdraw', 'uvdrawex', 'ctrlset',
            'ctrlexec', 'ctrldraw')


def model_vector(case) -> dict:
    """One vector's expected outputs (schema ``fforacle.anm.playback/1``)."""
    fam, a, st = case['case'], case['args'], case['state']
    ad = AnimeData(bytes.fromhex(st['rec'])) if st.get('rec') else None
    if ad is not None:
        ad.half_texel = bool(st.get('half', 0))
    if fam == 'loop':
        return {'ret': calc_loop_frame(ad, a['anim'], a['frame'])}
    if fam == 'index':
        return {'ret': calc_frame_index(ad, a['anim'], a['frame'])}
    if fam == 'rect':
        r = anime_rect(ad, a['anim'])
        return {'rect': [fx(v) for v in (r if r is not None else (0.0, 0.0, 0.0, 0.0))]}
    if fam == 'uvsize':
        r = uv_data_size(ad, a['sprite'])
        return {'ret': None if r is None else list(r)}
    gfx = Gfx()
    if fam == 'draw':
        draw_ops(ad, gfx, st['tex'], a['anim'], a['frame'], tuple(f32(v) for v in a['pos']),
                 a['flip'], a['colour'], ad.half_texel)
        return {'calls': gfx.ops}
    if fam == 'uvdraw':
        draw_uv_data(ad, gfx, st['tex'], a['sprite'], tuple(f32(v) for v in a['pos']),
                     a['anchor'], a['orient'], a['colour'] & 0xffffffff)
        return {'calls': gfx.ops}
    if fam == 'uvdrawex':
        draw_uv_data_ex(ad, gfx, st['tex'], a['sprite'], a['x'], a['y'], a['w'], a['h'],
                        a['anchor'], a['orient'], a['colour'] & 0xffffffff)
        return {'calls': gfx.ops}
    c = bytearray.fromhex(st['ctrl'])
    if fam == 'ctrlset':
        calls = ctrl_set_anime_data(c, bytes.fromhex(st['rec']), st.get('pad', 0),
                                    a.get('null') is None)
        return {'ctrl': c.hex(), 'calls': calls}
    if fam == 'ctrlexec':
        ctrl_set_anime_id(c, a['anim'])
        for _ in range(a['n']):
            ctrl_exec(c)
        return {'ctrl': c.hex()}
    if fam == 'ctrldraw':
        tex = st['tex']
        if ad is not None:
            c[C_DATA + 0x14] = int(bool(st.get('half', 0)))
        else:
            struct.pack_into('<Q', c, C_DATA, 0)
        single = tex[0] if tex else None
        ctrl_draw(c, ad if ad is not None else None, gfx, tex or [], single)
        return {'calls': gfx.ops}
    raise KeyError(fam)


def replay(vec):
    """(model output == ``vec['expect']``, the model output)."""
    got = model_vector(vec)
    return all(got.get(k) == v for k, v in vec['expect'].items()), got
