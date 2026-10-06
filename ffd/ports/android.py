"""The Android side of a port: the base data set, original image metadata, free ids,
and the reference patches FFOracle knows how to make.

The base is the user's own ``main.obb`` (raw entries, what the game reads) and/or an
extracted folder.  Raw entries keep each image's container and header — ICP (paletted,
logical size + GL filter bit), INP (PNG + filter bit) or plain PNG — which a converted
replacement keeps by default.  An extracted ``proper_obb`` folder only has the decoded
PNGs; without raw data the family defaults below apply (from the retail census
2026-10-05: every ``mon`` / ``mc`` / ``fldchr`` / ``efcimg`` ICP has a power-of-two
physical size; ``btlbg`` are INP 650x398).
"""

from __future__ import annotations

import io
import re
import struct
from pathlib import Path
from typing import Dict, Iterable, Mapping, Optional, Set, Tuple

from PIL import Image

#: family prefix -> (container, filter flag) seen in the retail OBB (majority)
FAMILY_DEFAULTS = {
    "mon": ("ICP", 0), "mc": ("ICP", 1), "fldchr": ("ICP", 0), "efcimg": ("ICP", 0),
    "btlbg": ("INP", 0), "feimg": ("INP", 0), "sysimg": ("ICP", 0), "sys_etc_img": ("ICP", 0),
}

#: monster models >= 512 are party-style sheets (SetBtlEnemyModel / Mobile class_16.method_646)
MONSTER_MODEL_LIMIT = 512

_STEM_RE = re.compile(r"^([a-z_]+?)(\d+)_(\d+)$")


def split_stem(stem: str) -> Optional[Tuple[str, int, int]]:
    m = _STEM_RE.match(stem)
    return (m.group(1), int(m.group(2)), int(m.group(3))) if m else None


def family_of(stem: str) -> Optional[str]:
    """``fldchr30_0`` -> ``fldchr``; also the three-number companions (``fldchr30_0_1``)."""
    s = split_stem(stem) or split_stem(stem.rsplit("_", 1)[0])
    return s[0] if s else None


class FolderFiles(Mapping):
    """Read-only name -> bytes view of a folder (flat, like an extracted OBB)."""

    def __init__(self, root):
        self.root = Path(root)
        self._names = sorted(p.name for p in self.root.iterdir() if p.is_file())

    def __getitem__(self, k):
        p = self.root / Path(k).name
        if not p.is_file():
            raise KeyError(k)
        return p.read_bytes()

    def __iter__(self):
        return iter(self._names)

    def __len__(self):
        return len(self._names)

    def __contains__(self, k):
        return (self.root / Path(str(k)).name).is_file()


class ProperView(Mapping):
    """Extracted (``proper``) names over raw OBB entries, decoded on demand (no 40-second
    full ICP decode of the OBB up front)."""

    def __init__(self, raw: Mapping[str, bytes]):
        from ..containers.obb import MSD_BASENAMES
        self.raw = raw
        self._map = {}
        for n in raw:
            self._map[self._proper(n, raw, MSD_BASENAMES)] = n

    @staticmethod
    def _proper(n, raw, msd) -> str:
        import os
        base, ext = os.path.splitext(n)
        head = raw[n][:24]
        if head[:3] == b"ICP":
            return base + ".png"
        if ext.lower() != ".dat":
            return n
        if head[:8] == b"\x89PNG\r\n\x1a\n" or (head[:3] == b"INP" and head[4:12] == b"\x89PNG\r\n\x1a\n"):
            return base + ".png"
        if head[:4] == b"OggS" or (head[:4] == b"mtxs" and head[16:20] == b"OggS"):
            return base + ".ogg"
        if os.path.basename(base) in msd:
            return base + ".msd"
        return n

    def raw_name(self, proper_name: str) -> Optional[str]:
        return self._map.get(proper_name)

    def __getitem__(self, k):
        from ..containers.obb import convert_for_proper_mode
        n = self._map[k]
        return convert_for_proper_mode(n, self.raw[n])[1]

    def __iter__(self):
        return iter(self._map)

    def __len__(self):
        return len(self._map)

    def __contains__(self, k):
        return k in self._map


class AndroidBase:
    """The Android data a port is applied to.

    ``raw`` maps OBB entry names to the bytes the game reads (``load_obb_as_dict(..,
    mode="raw")`` or a raw extraction folder); ``proper`` maps extracted names
    (``mon0_0.png``, ``msg0.msd``) to bytes.  Either may be missing; image metadata
    comes from ``raw`` when it has the entry."""

    def __init__(self, raw: Optional[Mapping[str, bytes]] = None, proper: Optional[Mapping[str, bytes]] = None,
                 obb_path: Optional[str] = None, proper_dir: Optional[str] = None):
        self.raw = raw
        self.proper = proper if proper is not None else (ProperView(raw) if raw is not None else None)
        self.obb_path = obb_path
        self.proper_dir = proper_dir

    # ---- construction --------------------------------------------------------------
    @classmethod
    def from_obb(cls, path, proper_dir=None) -> "AndroidBase":
        """Raw entries of ``main.obb``; extracted names come from ``proper_dir`` when given,
        otherwise from a lazily decoded view of the OBB."""
        from ..containers.obb import load_obb_as_dict
        raw = load_obb_as_dict(path, mode="raw")
        prop = FolderFiles(proper_dir) if proper_dir else None
        return cls(raw, prop, obb_path=str(path), proper_dir=str(proper_dir) if proper_dir else None)

    @classmethod
    def from_folders(cls, raw_dir=None, proper_dir=None) -> "AndroidBase":
        return cls(FolderFiles(raw_dir) if raw_dir else None,
                   FolderFiles(proper_dir) if proper_dir else None, proper_dir=str(proper_dir) if proper_dir else None)

    @classmethod
    def from_ffdata(cls, data) -> "AndroidBase":
        """Proper files from the workbench; raw entries too when an .obb file is loaded."""
        raw = None
        path = getattr(data, "obb_path", None)
        if path and str(path).lower().endswith(".obb") and Path(path).is_file():
            try:
                from ..containers.obb import load_obb_as_dict
                raw = load_obb_as_dict(path, mode="raw")
            except Exception:
                raw = None
        proper = getattr(data, "obb_files", None)
        pdir = str(path) if path and Path(path).is_dir() else None
        return cls(raw, proper, obb_path=str(path) if raw is not None else None, proper_dir=pdir)

    # ---- names ----------------------------------------------------------------------
    def names(self) -> Set[str]:
        out = set()
        for m in (self.raw, self.proper):
            if m is not None:
                out.update(m)
        return out

    def stems(self) -> Set[str]:
        return {Path(n).stem for n in self.names()}

    def raw_name(self, stem: str) -> str:
        """The OBB entry name of an image stem (``.dat`` unless the OBB stores ``.png``)."""
        if self.raw is not None:
            for ext in (".dat", ".png"):
                if stem + ext in self.raw:
                    return stem + ext
        if stem[:1].isupper() or family_of(stem) is None:
            # TitleLogo.png, moogle.png ... keep a .png entry name
            return stem + ".png"
        return stem + ".dat"

    @staticmethod
    def proper_name(stem: str) -> str:
        return stem + ".png"

    def family_ids(self, prefix: str) -> Dict[int, Set[int]]:
        ids: Dict[int, Set[int]] = {}
        for st in self.stems():
            s = split_stem(st)
            if s and s[0] == prefix:
                ids.setdefault(s[1], set()).add(s[2])
        return ids

    def free_id(self, prefix: str, taken: Iterable[int] = (), start: int = 0,
                limit: Optional[int] = None) -> int:
        used = set(self.family_ids(prefix)) | set(taken)
        if limit is None:
            limit = MONSTER_MODEL_LIMIT if prefix == "mon" else 1 << 15
        i = start
        while i in used:
            i += 1
        if i >= limit:
            raise ValueError(f"no free {prefix} id below {limit}")
        return i

    # ---- originals ------------------------------------------------------------------
    def original_raw(self, stem: str) -> Optional[bytes]:
        if self.raw is None:
            return None
        n = self.raw_name(stem)
        return self.raw[n] if n in self.raw else None

    def original_image(self, stem: str) -> Optional[Image.Image]:
        b = self.original_raw(stem)
        if b is not None:
            try:
                return decode_container(b)
            except Exception:
                pass
        if self.proper is not None and self.proper_name(stem) in self.proper:
            try:
                im = Image.open(io.BytesIO(self.proper[self.proper_name(stem)]))
                im.load()
                return im.convert("RGBA")
            except Exception:
                return None
        return None

    def meta(self, stem: str) -> dict:
        """container, filter, logical (w, h), size (w, h), source ('raw' | 'proper' | 'default')."""
        b = self.original_raw(stem)
        if b is not None:
            m = container_meta(b)
            m["source"] = "raw"
            return m
        fam = family_of(stem)
        cont, filt = FAMILY_DEFAULTS.get(fam, ("PNG", 0))
        size = None
        if self.proper is not None and self.proper_name(stem) in self.proper:
            try:
                size = Image.open(io.BytesIO(self.proper[self.proper_name(stem)])).size
            except Exception:
                size = None
        return {"container": cont, "filter": filt, "logical": size, "size": size,
                "source": "proper" if size else "default"}

    def file(self, name: str) -> Optional[bytes]:
        for m in (self.raw, self.proper):
            if m is not None and name in m:
                return m[name]
        return None


# ---- containers ---------------------------------------------------------------------

def container_meta(b: bytes) -> dict:
    if b[:3] == b"ICP":
        lw, lh, pw, ph = struct.unpack_from("<4h", b, 4)
        return {"container": "ICP", "filter": b[3] & 1, "logical": (lw, lh), "size": (pw, ph)}
    if b[:3] == b"INP":
        im = Image.open(io.BytesIO(b[4:]))
        return {"container": "INP", "filter": b[3] & 1, "logical": im.size, "size": im.size}
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        im = Image.open(io.BytesIO(b))
        return {"container": "PNG", "filter": 0, "logical": im.size, "size": im.size}
    return {"container": "?", "filter": 0, "logical": None, "size": None}


def decode_container(b: bytes) -> Image.Image:
    """RGBA of an ICP / INP / PNG entry (ICP via the toolkit's decoder)."""
    if b[:3] == b"ICP":
        from ..containers.obb import decode_icp
        r = decode_icp(b)
        im = Image.open(io.BytesIO(r)) if isinstance(r, (bytes, bytearray)) else r
        return im.convert("RGBA")
    if b[:3] == b"INP":
        b = b[4:]
    im = Image.open(io.BytesIO(b))
    im.load()
    return im.convert("RGBA")


def decode_icp_engine(b: bytes) -> Tuple[Image.Image, Tuple[int, int], bool]:
    """Decode an ICP the way the Android engine / FFSeraph do: the first embedded pixel's
    B, G, R bytes give the channel that carries each byte of the packed stream (an
    independent check of :func:`decode_container` and of the encoder's marker pixel)."""
    lw, lh, w, h = struct.unpack_from("<4h", b, 4)
    emb = Image.open(io.BytesIO(b[12:])).convert("RGBA")
    px = emb.tobytes()
    bgra = (2, 1, 0, 3)
    order = [-1, -1, -1, -1]
    for i in range(4):
        marker = px[bgra[i]]
        if marker >= 128:
            if i != 0:
                continue
            marker = 3
        if marker > 3:
            raise ValueError("ICP channel marker outside the permutation table")
        order[marker] = bgra[i]
    if min(order[:3]) < 0:
        raise ValueError("incomplete ICP channel permutation")

    def packed(at: int) -> int:
        return px[(at // 3) * 4 + order[at % 3]]

    out = bytearray(w * h * 4)
    for i in range(w * h):
        idx = packed(4 + 1024 + i)
        for c in range(4):
            out[i * 4 + c] = packed(4 + idx * 4 + c)
    return Image.frombytes("RGBA", (w, h), bytes(out)), (lw, lh), bool(b[3] & 1)


# ---- monster records (boot_data §9, references to mon{model}_{variant}) -----------------

_ANDROID_MONSTER_TOC = 0x24


def monster_records(boot: bytes, toc: int = _ANDROID_MONSTER_TOC, endian: str = "<") -> list:
    """Android boot_data §9 records with the file offset of each 64-byte body.

    Same walk as ``ffd.monsters.parser`` (u16-BE count, then pascal name + body or a
    0xff gap); body[56..57] BE = model, body[58] = model variant."""
    fmt = endian + "I"
    start, end = struct.unpack_from(fmt, boot, toc)[0], struct.unpack_from(fmt, boot, toc + 4)[0]
    sec = boot[start:end]
    count = (sec[0] << 8) | sec[1]
    p, out = 2, []
    for i in range(count):
        if p >= len(sec):
            break
        if sec[p] == 0xFF:
            p += 1
            continue
        n = sec[p]
        name = sec[p + 1:p + 1 + n]
        p += 1 + n
        body_off = start + p
        body = boot[body_off:body_off + 64]
        p += 64
        out.append({"id": i, "name": name.decode("shift_jis", errors="replace"), "body_offset": body_off,
                    "model": (body[56] << 8) | body[57], "variant": body[58]})
    return out


def patch_monster_models(boot: bytes, changes: Mapping[int, Tuple[int, int]]) -> bytes:
    """Point monster records at another ``mon{model}_{variant}`` (in place, same size)."""
    recs = {r["id"]: r for r in monster_records(boot)}
    b = bytearray(boot)
    for mid, (model, var) in changes.items():
        if mid not in recs:
            raise KeyError(f"monster {mid} has no record")
        o = recs[mid]["body_offset"]
        b[o + 56] = (model >> 8) & 0xFF
        b[o + 57] = model & 0xFF
        b[o + 58] = var & 0xFF
    return bytes(b)


def monsters_using(boot: bytes, model: int, variant: int) -> list:
    return [r["id"] for r in monster_records(boot) if (r["model"], r["variant"]) == (model, variant)]
