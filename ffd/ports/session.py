"""Workbench state shared by the Ports views: the open port set, the Android base and
the Mobile sources (cached; rebuilt when the loaded data changes)."""

from __future__ import annotations

import os
import re
from typing import Callable, List, Optional

from .android import AndroidBase, FolderFiles
from .model import PortSet, load_portset, save_portset
from .sources import MobileSources

PROJECT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def slot_label(stem: str) -> str:
    from ..constants import SP_SLOTS
    if stem in SP_SLOTS:
        return stem
    m = re.match(r"^Chapter\s*(\d+)$", stem)
    if m and f"Chapter {m.group(1)}" in SP_SLOTS:
        return f"Chapter {m.group(1)}"
    return stem


def default_proper_dir() -> Optional[str]:
    env = os.environ.get("FFD_PROPER_OBB")
    if env and os.path.isdir(env):
        return env
    cand = os.path.join(PROJECT, "Android", "proper_obb")
    return cand if os.path.isdir(cand) else None


class PortSession:
    def __init__(self, data):
        self.data = data
        self.portset = PortSet()
        self.path: Optional[str] = None
        self.dirty = False
        self.obb_override: Optional[str] = None      # a main.obb chosen in the Ports views
        self.raw_override: Optional[str] = None      # or a raw extraction folder
        self.proper_dir: Optional[str] = default_proper_dir()
        self._base = None
        self._base_key = None
        self._sources = None
        self._listeners: List[Callable[[], None]] = []
        if data is not None and hasattr(data, "add_listener"):
            data.add_listener(self._data_changed)

    # ---- listeners --------------------------------------------------------------------
    def add_listener(self, cb):
        self._listeners.append(cb)

    def changed(self, dirty: bool = True):
        if dirty:
            self.dirty = True
        for cb in list(self._listeners):
            try:
                cb()
            except Exception:
                pass

    def _data_changed(self):
        self._sources = None
        self._base = None

    # ---- port set -----------------------------------------------------------------------
    def new(self):
        self.portset, self.path, self.dirty = PortSet(), None, False
        self.changed(False)

    def open(self, path: str):
        self.portset, self.path, self.dirty = load_portset(path), path, False
        self.changed(False)

    def save(self, path: Optional[str] = None):
        path = path or self.path
        if not path:
            raise ValueError("no file name")
        for label, files in self.sources().slots.items():
            sp = self._sp_path(label)
            if sp:
                self.portset.sources[label] = sp
        save_portset(self.portset, path)
        self.path, self.dirty = path, False
        self.changed(False)

    # ---- data ---------------------------------------------------------------------------
    def _sp_path(self, label: str) -> Optional[str]:
        paths = getattr(self.data, "sp_paths", {}) or {}
        if paths.get(label):
            return str(paths[label])
        return self._sp_dir_paths().get(label)

    def _sp_dir_paths(self) -> dict:
        try:
            from ..services.mobile import scratchpads
            return {slot_label(os.path.splitext(os.path.basename(p))[0]): p for p in scratchpads()}
        except Exception:
            return {}

    def sources(self) -> MobileSources:
        if self._sources is None:
            from ..containers import parse_sp
            slots = {k: v for k, v in (getattr(self.data, "sp_slots", {}) or {}).items() if v}
            loaded = {os.path.normcase(os.path.abspath(str(p)))
                      for p in (getattr(self.data, "sp_paths", {}) or {}).values() if p}
            for label, p in self._sp_dir_paths().items():
                if label not in slots and os.path.normcase(os.path.abspath(p)) not in loaded:
                    try:
                        slots[label] = parse_sp(p)
                    except Exception:
                        pass
            base = self.base()
            from .sources import jar_files
            jar = jar_files(getattr(self.data, "jar_path", None), getattr(self.data, "jar_files", None))
            self._sources = MobileSources(slots, base.raw if base.raw is not None else base.proper, jar)
        return self._sources

    def base(self) -> AndroidBase:
        from ..services.assets import default_raw_dir
        obb = self.obb_override or (getattr(self.data, "obb_path", None)
                                    if str(getattr(self.data, "obb_path", "") or "").lower().endswith(".obb") else None)
        raw_dir = self.raw_override or (None if obb else default_raw_dir())
        key = (obb, raw_dir, id(getattr(self.data, "obb_files", None)), self.proper_dir)
        if self._base is None or self._base_key != key:
            raw = None
            if obb:
                from ..containers.obb import load_obb_as_dict
                raw = load_obb_as_dict(obb, mode="raw")
            elif raw_dir:
                raw = FolderFiles(raw_dir)
            proper = getattr(self.data, "obb_files", None) or (FolderFiles(self.proper_dir) if self.proper_dir else None)
            self._base = AndroidBase(raw, proper, obb_path=obb, proper_dir=self.proper_dir)
            self._base_key = key
        return self._base

    def describe_base(self) -> str:
        b = self.base()
        raw = (f"main.obb {os.path.basename(b.obb_path)}" if b.obb_path else
               f"raw folder {getattr(b.raw, 'root', '')}" if isinstance(b.raw, FolderFiles) else "no raw data")
        prop = "loaded files" if getattr(self.data, "obb_files", None) else (
            f"folder {self.proper_dir}" if self.proper_dir else "none")
        return f"Android base: {raw}; extracted: {prop}"

    def ctx(self) -> dict:
        try:
            return {"tileset_builds": self.data.custom_palettes(),
                    "sp_paths": {**self._sp_dir_paths(),
                                 **(getattr(self.data, "sp_paths", {}) or {})}}
        except Exception:
            return {}


def get_session(data) -> PortSession:
    s = getattr(data, "_ports_session", None)
    if s is None:
        s = PortSession(data)
        try:
            data._ports_session = s
        except Exception:
            pass
    return s
