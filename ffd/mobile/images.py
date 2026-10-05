"""FFL Mobile image packs as the jar loads them (``class_2.method_45`` .. ``method_47``).

Every Mobile picture pack (``chpk``, ``ene``, ``bg``, ``bip`` groups, ``feimg``, ``img_etc``,
``cpk``) is a BE u32 offset table (``n`` offsets = ``n - 1`` entries + the end) over
entries.  An entry is itself an offset table: sub 0 is the picture, subs 1.. are
alternative palettes (``nc x 3`` RGB bytes).  The picture is an ``ic`` image (converted
to a BMP by ``method_52``), a GIF (Chapter1 / Online monsters) or a BMP; a ``PK`` entry
is a zip whose member ``"0"`` holds the entry.  Index 0 is always transparent
(``setTransparentIndex(0)``).  A palette variant replaces the first ``nc`` colours.

Empty entries (zero length) are assets the chapter does not ship.
"""

from __future__ import annotations

import io
import zipfile
from typing import Iterator, List, Optional, Tuple

from PIL import Image

from ..images.ic import parse_ic, render_ic, _decode_palette_rgb


def _u32(b: bytes, o: int) -> int:
    return int.from_bytes(b[o:o + 4], "big")


def entry_count(pack: bytes) -> int:
    return _u32(pack, 0) // 4 - 1 if len(pack) >= 4 else 0


def entry_blob(pack: bytes, entry: int) -> Optional[bytes]:
    """The raw entry (unzipped when stored as ``PK``) or None when empty / out of range."""
    if entry < 0 or entry >= entry_count(pack):
        return None
    a, b = _u32(pack, 4 * entry), _u32(pack, 4 * entry + 4)
    if b - a <= 0:
        return None
    blob = pack[a:b]
    if blob[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            blob = z.read("0")
    return blob


def variant_count(pack: bytes, entry: int) -> int:
    """Number of palettes (base + alternatives) of an entry; 0 when empty."""
    blob = entry_blob(pack, entry)
    if blob is None or len(blob) < 8:
        return 0
    n = _u32(blob, 0) // 4
    return max(1, n - 1) if n >= 2 else 1


def picture_kind(pack: bytes, entry: int) -> Optional[str]:
    blob = entry_blob(pack, entry)
    if blob is None:
        return None
    p = _u32(blob, 0)
    head = blob[p:p + 3]
    if head[:2] == b"ic":
        return "ic"
    if head == b"GIF":
        return "gif"
    if head[:2] == b"BM":
        return "bmp"
    return None


def _subs(blob: bytes) -> List[Tuple[int, int]]:
    n = _u32(blob, 0) // 4
    offs = [_u32(blob, 4 * k) for k in range(n)]
    return [(offs[k], offs[k + 1]) for k in range(n - 1)]


def entry_image(pack: bytes, entry: int, variant: int = 0, indexed: bool = False) -> Optional[Image.Image]:
    """Render one entry with one palette like the handset (RGBA, index 0 transparent).

    ``indexed=True`` returns a 'P' image whose palette index 0 is the transparent colour
    (useful to keep the original index order when re-encoding)."""
    blob = entry_blob(pack, entry)
    if blob is None:
        return None
    subs = _subs(blob)
    if not subs or subs[0][1] - subs[0][0] <= 0:
        return None
    p0 = subs[0][0]
    pal_raw = None
    if variant > 0 and variant < len(subs) and subs[variant][1] - subs[variant][0] > 0:
        pal_raw = blob[subs[variant][0]:subs[variant][1]]
    head = blob[p0:p0 + 3]
    if head[:2] == b"ic":
        ic = parse_ic(blob, p0)
        if ic is None:
            return None
        pal = list(ic.palette)
        if pal_raw is not None:
            alt = _decode_palette_rgb(pal_raw, min(ic.nc, len(pal_raw) // 3))
            pal[:len(alt)] = alt
        img = render_ic(ic, pal)
        if indexed:
            return _to_indexed(img, pal)
        return img
    if head == b"GIF" or head[:2] == b"BM":
        im = Image.open(io.BytesIO(blob[p0:subs[0][1]]))
        im.load()
        if im.mode != "P":
            return im.convert("RGBA")
        pal = im.getpalette() or []
        ncol = len(pal) // 3
        if pal_raw is not None:
            k = min(ncol, len(pal_raw) // 3)
            pal[:3 * k] = list(pal_raw[:3 * k])
            im.putpalette(pal)
        if indexed:
            im.info["transparency"] = 0
            return im
        rgba = im.convert("RGB").convert("RGBA")
        mask = im.point(lambda v: 0 if v == 0 else 255, "L")
        rgba.putalpha(mask)
        return rgba
    return None


def _to_indexed(rgba: Image.Image, pal) -> Image.Image:
    """Rebuild the 'P' image of an ic render (index 0 transparent)."""
    out = Image.new("P", rgba.size, 0)
    flat = []
    for c in pal[:256]:
        flat.extend(c)
    flat += [0] * (768 - len(flat))
    out.putpalette(flat)
    lut = {}
    for i, c in enumerate(pal[:256]):
        lut.setdefault(tuple(c) + (255,), i)
    px = out.load()
    src = rgba.load()
    for y in range(rgba.height):
        for x in range(rgba.width):
            c = src[x, y]
            px[x, y] = 0 if c[3] == 0 else lut.get(c, 0)
    out.info["transparency"] = 0
    return out


def iter_entries(pack: bytes) -> Iterator[Tuple[int, int, str]]:
    """(entry, n_palettes, kind) for every non-empty entry."""
    for e in range(entry_count(pack)):
        k = picture_kind(pack, e)
        if k is not None:
            yield e, variant_count(pack, e), k


# ---- bip.dat: three packs back to back ---------------------------------------------

def bip_groups(bip: bytes) -> List[bytes]:
    """The three sub-packs of ``bip.dat`` (``method_558`` reads group 0 = icons, ...)."""
    offs = [_u32(bip, 4 * k) for k in range(4)]
    end = offs[3] if offs[3] > offs[2] else len(bip)
    bounds = offs[:3] + [end]
    return [bip[bounds[k]:bounds[k + 1]] for k in range(3)]


# ---- battle background (bganm over bg) ---------------------------------------------

BATTLE_BG_SIZE = (240, 184)       # class_16.method_609 clips to (0, 0, 240, 184) after a black fill


def battle_background(files, bg_id: int, variant: int = 0, frame: int = 0,
                      background=(0, 0, 0, 255)) -> Optional[Image.Image]:
    """Compose a Mobile battle background like ``class_16.method_608`` + ``method_609``.

    ``bganm`` entry ``bg_id`` is a class_18 animation whose image slots name ``bg.dat``
    entries; every slot is loaded with palette ``variant``; the frame is drawn at (0, 0)
    over black inside a 240x184 clip."""
    from .anim import parse_anim, render_frame
    bganm, bg = files.get("bganm.dat"), files.get("bg.dat")
    if not bganm or not bg:
        return None
    n = _u32(bganm, 0) // 4 - 1
    if bg_id < 0 or bg_id >= n:
        return None
    a, b = _u32(bganm, 4 * bg_id), _u32(bganm, 4 * bg_id + 4)
    if b - a <= 0:
        return None
    an = parse_anim(bganm, a)
    imgs = {}
    for slot, ident in enumerate(an.images):
        if ident >= 0:
            im = entry_image(bg, ident, variant)
            if im is not None:
                imgs[slot] = im
    if not imgs:
        return None
    return render_frame(an, imgs, 0, frame, size=BATTLE_BG_SIZE, background=background)


def battle_background_ids(files) -> List[Tuple[int, int]]:
    """(bg id, palettes) of every background a chapter can show."""
    from .anim import parse_anim, iter_pack
    bganm, bg = files.get("bganm.dat"), files.get("bg.dat")
    out = []
    if not bganm or not bg:
        return out
    for i, off in iter_pack(bganm):
        an = parse_anim(bganm, off)
        ids = [x for x in an.images if x >= 0]
        if ids and entry_blob(bg, ids[0]) is not None:
            out.append((i, variant_count(bg, ids[0])))
    return out
