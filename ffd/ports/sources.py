"""Where Mobile assets come from: chapter scratchpads and the Android OBB's Mobile leftovers.

The Android OBB still ships four retained Mobile-format packs — ``bg.dat``,
``bganm.dat``, ``bip.dat`` and ``feimg.dat`` (``Mobile_Assets_In_Android_Version_unused``).
They include all 20 battle background records and 45 palette variants in the local
retail corpus, while each dumped chapter only carries the 7–11 it uses. The Android
decompile still calls BufferControl::Set for bganm.dat, so retention does not imply
that the program never reads a file. They are offered as
the source slot :data:`~ffd.ports.model.LEFTOVER_SLOT`.

A *pack* name is a Mobile file name (``ene.dat``, ``chpk.dat``, ``img_etc.dat`` ...);
``bip.dat#0`` .. ``#2`` address the three groups of ``bip.dat``; ``cpk`` addresses map
tilesets by their boot_data cpk id.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Mapping, Optional, Tuple

from PIL import Image

from ..mobile.images import (bip_groups, entry_image, iter_entries, battle_background,
                             battle_background_ids, BATTLE_BG_SIZE)
from .model import LEFTOVER_SLOT

LEFTOVER_FILES = ("bg.dat", "bganm.dat", "bip.dat", "feimg.dat")
#: what the ports read from the Mobile jar itself (the battle UI bitmaps)
JAR_FILES = ("icon_all.bmp", "btl_system.bmp")


def jar_files(path=None, loaded: Optional[Mapping[str, bytes]] = None) -> Dict[str, bytes]:
    """The :data:`JAR_FILES` of the user's jar: ``loaded`` (a jar the workbench opened), else
    ``path``, else ``$FFL_MOBILE_JAR`` / ``<project>/Mobile/Final_Fantasy_Legends.jar``."""
    if loaded:
        return {n: bytes(loaded[n]) for n in JAR_FILES if n in loaded}
    import os
    import zipfile
    if path is None:
        from ..mobile.jvm import DEFAULT_JAR
        path = os.environ.get("FFL_MOBILE_JAR") or str(DEFAULT_JAR)
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            return {n: z.read(n) for n in JAR_FILES if n in names}
    except (OSError, zipfile.BadZipFile):
        return {}

#: Mobile picture packs offered as whole pictures (kind "picture")
PICTURE_PACKS = ("ene.dat", "bg.dat", "feimg.dat", "img_etc.dat", "chpk.dat",
                 "bip.dat#0", "bip.dat#1", "bip.dat#2")


class MobileSources:
    """Slot label -> Mobile file dict, plus image access with the jar's rules."""

    def __init__(self, slots: Mapping[str, Mapping[str, bytes]], leftovers: Optional[Mapping[str, bytes]] = None,
                 jar: Optional[Mapping[str, bytes]] = None):
        self.slots: Dict[str, Mapping[str, bytes]] = {k: v for k, v in slots.items() if v}
        if leftovers:
            lo = {n: leftovers[n] for n in LEFTOVER_FILES if n in leftovers}
            if lo:
                self.slots[LEFTOVER_SLOT] = lo
        #: the UI bitmaps of the Mobile jar (``icon_all.bmp``, ``btl_system.bmp``), or {}
        self.jar: Dict[str, bytes] = {n: bytes(jar[n]) for n in JAR_FILES if jar and n in jar}
        self._tile_resolvers = {}

    # ---- construction -------------------------------------------------------------
    @classmethod
    def from_ffdata(cls, data) -> "MobileSources":
        leftovers = None
        files = getattr(data, "obb_files", None)
        if files:
            leftovers = {n: files[n] for n in LEFTOVER_FILES if n in files}
        return cls(getattr(data, "sp_slots", {}) or {}, leftovers)

    @classmethod
    def from_paths(cls, sp_paths: Mapping[str, str], android_files: Optional[Mapping[str, bytes]] = None,
                   jar: Optional[Mapping[str, bytes]] = None):
        from ..containers import parse_sp
        slots = {label: parse_sp(p) for label, p in sp_paths.items() if p}
        lo = None
        if android_files is not None:
            lo = {n: android_files[n] for n in LEFTOVER_FILES if n in android_files}
        return cls(slots, lo, jar)

    # ---- access -----------------------------------------------------------------------
    def labels(self) -> List[str]:
        return list(self.slots)

    def files(self, slot: str) -> Mapping[str, bytes]:
        if slot not in self.slots:
            raise KeyError(f"Mobile source {slot!r} is not loaded")
        return self.slots[slot]

    def pack(self, slot: str, pack: str) -> Optional[bytes]:
        files = self.files(slot)
        if pack.startswith("bip.dat#"):
            bip = files.get("bip.dat")
            if not bip:
                return None
            return bip_groups(bip)[int(pack.split("#", 1)[1])]
        return files.get(pack)

    def image(self, slot: str, pack: str, entry: int, palette: int = 0) -> Optional[Image.Image]:
        if pack == "cpk":
            return self.tileset(slot, entry, palette)
        data = self.pack(slot, pack)
        if data is None:
            return None
        return entry_image(data, entry, palette)

    def entries(self, slot: str, pack: str) -> List[Tuple[int, int, str]]:
        """(entry, palettes, kind) of every non-empty entry."""
        if pack == "cpk":
            return [(e, n, "cpk") for e, n in self.tilesets(slot)]
        if pack == "bganm.dat":
            return [(i, n, "bganm") for i, n in self.battle_backgrounds(slot)]
        data = self.pack(slot, pack)
        return list(iter_entries(data)) if data else []

    # ---- battle effects ---------------------------------------------------------------
    def effects(self, slot: str) -> List[Tuple[int, int, int]]:
        """(bank, entry, palette variants) of every btlefc.dat record of a slot."""
        files = self.files(slot)
        if "btlefc.dat" not in files or "btlanm.dat" not in files:
            return []
        from ..mobile.effects import iter_records, parse_record
        out = []
        for b, e in iter_records(files["btlefc.dat"]):
            try:
                out.append((b, e, parse_record(files["btlefc.dat"], b, e).n_variants))
            except Exception:
                continue
        return out

    # ---- battle backgrounds --------------------------------------------------------
    def battle_backgrounds(self, slot: str) -> List[Tuple[int, int]]:
        return battle_background_ids(self.files(slot))

    def battle_background(self, slot: str, bg_id: int, palette: int = 0, frame: int = 0) -> Optional[Image.Image]:
        return battle_background(self.files(slot), bg_id, palette, frame)

    # ---- tilesets (cpk) --------------------------------------------------------------
    def tile_resolver(self, slot: str):
        if slot not in self._tile_resolvers:
            from ..tilesets.parser import MobileTilesetResolver
            self._tile_resolvers[slot] = MobileTilesetResolver(self.files(slot))
        return self._tile_resolvers[slot]

    def tilesets(self, slot: str) -> List[Tuple[int, int]]:
        files = self.files(slot)
        if "boot_data.dat" not in files:
            return []
        from ..sprites.mobile_tile_to_android import count_cpk_palettes
        r = self.tile_resolver(slot)
        out = []
        for cid in sorted(r.cpk_index):
            if cid == 255:
                continue
            try:
                n = count_cpk_palettes(files, cid)
            except Exception:
                n = 1
            out.append((cid, max(1, n)))
        return out

    def tileset(self, slot: str, cpk_id: int, palette: int = 0) -> Optional[Image.Image]:
        img = self.tile_resolver(slot).get(cpk_id, palette)
        return img.convert("RGBA") if img is not None else None


def iter_assets(src: MobileSources, kinds: Iterable[str] = ("monster", "battle_bg", "picture", "character", "tileset")):
    """(kind, slot, pack, entry, palettes) for the asset browser."""
    if "battle_ui" in kinds:
        for k, name in enumerate(JAR_FILES):
            if name in src.jar:
                yield "battle_ui", "Mobile jar", name, k, 1
    for slot in src.labels():
        files = src.files(slot)
        for kind in kinds:
            if kind == "monster" and "ene.dat" in files:
                for e, n, _k in src.entries(slot, "ene.dat"):
                    yield kind, slot, "ene.dat", e, n
            elif kind == "battle_bg" and "bganm.dat" in files:
                for e, n in src.battle_backgrounds(slot):
                    yield kind, slot, "bganm.dat", e, n
            elif kind == "character" and "chpk.dat" in files:
                for e, n, _k in src.entries(slot, "chpk.dat"):
                    yield kind, slot, "chpk.dat", e, n
            elif kind == "tileset":
                for e, n in src.tilesets(slot):
                    yield kind, slot, "cpk", e, n
            elif kind == "effect":
                for b, e, n in src.effects(slot):
                    yield kind, slot, "btlefc.dat", (b, e), n
            elif kind == "weapons" and "bip.dat" in files and "btlanm.dat" in files:
                for e, n, _k in src.entries(slot, "bip.dat#0"):
                    yield kind, slot, "bip.dat#0", e, n
            elif kind == "picture":
                for pk in PICTURE_PACKS:
                    if pk.split("#")[0] in files:
                        for e, n, _k in src.entries(slot, pk):
                            yield kind, slot, pk, e, n


__all__ = ["MobileSources", "iter_assets", "jar_files", "LEFTOVER_FILES", "JAR_FILES", "PICTURE_PACKS",
           "BATTLE_BG_SIZE"]
