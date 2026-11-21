"""The port set: which Mobile assets to bring over, how, and where they land (JSON v1).

::

    {"format": "fforacle-ports", "version": 1, "name": "...", "notes": "...",
     "sources": {"Chapter 3": "/path/to/assets/Chapter3.sp"},      # optional path hints per slot
     "items": [
        {"id": "m1", "enabled": true, "kind": "monster",
         "source": {"slot": "Chapter 3", "pack": "ene.dat", "entry": 12, "palette": 0},
         "target": {"id": 12, "variant": 0, "mode": "replace", "rewire": []},
         "options": {"scale": 2, "filter": 1},
         "note": ""}]}

Battle effects (``kind`` ``effect``) name records instead of files::

        {"kind": "effect", "source": {"slot": "Chapter 3", "bank": 4, "entry": 18, "variant": -1},
         "target": {"bank": 4, "entry": 18, "mode": "replace"},
         "options": {"keep": ["events", "actors", "weapons"], "keep_variants": "auto", "smooth": false}}

Weapon art (``kind`` ``weapons``, at most one item) replaces every weapon at once::

        {"kind": "weapons", "source": {"slot": "Gladiator Hall"}, "target": {"mode": "replace"},
         "options": {"swings": true}}

The battle UI (``kind`` ``battle_ui``, at most one item) paints the jar's UI bitmaps into the
Android UI sheets; the slot gives the status-overlay animations (``btlanm.dat`` bank 6)::

        {"kind": "battle_ui", "source": {"slot": "Gladiator Hall"}, "target": {"mode": "replace"},
         "options": {"groups": ["numbers", "cursors", "status", "windows"]}}

``kind`` picks the converter (:data:`KINDS`).  ``target.mode`` is ``replace`` (write the
Android file of that id) or ``add`` (write a new id; :mod:`.build` picks a free one when
``id`` is null and rewires the references it knows — monster records for ``monster``).
Options missing from an item take the kind's defaults (:func:`effective_options`).
"""

from __future__ import annotations

import copy
import json
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

FORMAT = "fforacle-ports"
VERSION = 1

#: slot label of the Mobile-format packs that ship (unused) inside the Android OBB
LEFTOVER_SLOT = "Android leftovers"

#: kind -> (Android family prefix, Mobile pack, description)
KINDS = {
    "monster":   ("mon",    "ene.dat",     "Battle monster (ene.dat entry = model id -> mon{id}_{variant})"),
    "battle_bg": ("btlbg",  "bganm.dat",   "Battle background (bganm over bg.dat -> btlbg{id}_{variant})"),
    "picture":   (None,     None,          "Any Mobile picture -> any Android image (whole-image)"),
    "character": ("fldchr", "chpk.dat",    "Character sheet (chpk -> fldchr via a mapping spec)"),
    "tileset":   ("mc",     "cpk",         "Map tileset (cpk -> mc{id}_{variant}, honours saved builds)"),
    "effect":    (None,     "btlefc.dat",  "Battle effect (btlefc bank/entry -> btlefc_sp + btlanm_sp + efcimg)"),
    "weapons":   ("efcimg0_", "bip.dat",   "Weapon art (bip.dat group 0 + btlanm bank 2 -> efcimg0_* + "
                                           "btlanm_sp bank 2 + the swing effects)"),
    "battle_ui": ("sysimg",  "jar",        "Battle UI (jar icon_all / btl_system + btlanm bank 6 -> sysimg0 / 1 "
                                           "+ sysanm.dat)"),
}

#: per-kind default options (see ffd.ports.convert for the meaning of each key)
DEFAULTS: Dict[str, dict] = {
    "monster": {"scale": 2, "crop": "none", "canvas": "pow2", "h_align": "left", "v_align": "top",
                "offset": [0, 0], "fill": "none", "container": "ICP", "filter": 1,
                "logical": "content"},
    "battle_bg": {"scale": 3, "frame": 0, "canvas": "android", "canvas_size": [650, 398],
                  "h_align": "center", "v_align": "top", "offset": [0, -48], "fill": "wrap",
                  "fill_color": [0, 0, 0, 255], "container": "INP", "filter": 1,
                  "logical": "canvas"},
    "picture": {"scale": 2, "crop": "none", "canvas": "own", "canvas_size": None,
                "h_align": "left", "v_align": "top", "offset": [0, 0], "fill": "none",
                "fill_color": [0, 0, 0, 0], "container": "auto", "filter": "auto",
                "logical": "content"},
    "character": {"spec": "auto", "container": "auto", "filter": "auto", "logical": "original",
                  "menu_sheet": True},
    "tileset": {"use_build": True, "fill_from_android": True, "container": "auto",
                "filter": "auto", "logical": "canvas"},
    "effect": {"keep": ["events", "actors", "weapons"], "keep_variants": "auto", "smooth": False,
               "monster": None},
    # swings: also convert every Android effect with a weapon layer (else only the pictures and
    # the swing animations change, and the Android swing effects show the Mobile art)
    "weapons": {"animations": True, "swings": True},
    # groups: numbers (damage / heal digits), cursors (hand, act cursor), status (status
    # icons and overlays), windows (window frame, gauge frame)
    "battle_ui": {"groups": ["numbers", "cursors", "status", "windows"]},
}


@dataclass
class PortItem:
    kind: str
    source: dict
    target: dict = field(default_factory=dict)
    options: dict = field(default_factory=dict)
    enabled: bool = True
    note: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    def to_json(self) -> dict:
        return {"id": self.id, "enabled": self.enabled, "kind": self.kind,
                "source": dict(self.source), "target": dict(self.target),
                "options": dict(self.options), "note": self.note}

    @classmethod
    def from_json(cls, d: dict) -> "PortItem":
        return cls(kind=d["kind"], source=dict(d.get("source") or {}),
                   target=dict(d.get("target") or {}), options=dict(d.get("options") or {}),
                   enabled=bool(d.get("enabled", True)), note=d.get("note", ""),
                   id=d.get("id") or uuid.uuid4().hex[:8])

    def label(self) -> str:
        s, t = self.source, self.target
        if self.kind == "battle_ui":
            o = effective_options(self)
            return f"[battle_ui] Mobile jar + {s.get('slot', '?')}: {', '.join(o.get('groups') or [])}"
        if self.kind == "weapons":
            o = effective_options(self)
            return (f"[weapons] {s.get('slot', '?')}: every weapon picture (efcimg0_*) + swing animations"
                    f"{' + swing effects' if o.get('swings') else ''}")
        if self.kind == "effect":
            v = s.get("variant", -1)
            return (f"[effect] {s.get('slot', '?')}:btlefc {s.get('bank', '?')}:{s.get('entry', '?')}"
                    f"{'' if v is None or v < 0 else f' v{v}'} -> btlefc_sp {effect_target_label(self)}"
                    f" ({t.get('mode', 'replace')})")
        src = f"{s.get('slot', '?')}:{s.get('pack', '?')}#{s.get('entry', '?')}/p{s.get('palette', 0)}"
        tgt = t.get("stem") or (f"{KINDS.get(self.kind, (None,))[0] or '?'}"
                                f"{t.get('id') if t.get('id') is not None else '*'}_{t.get('variant', 0)}")
        return f"[{self.kind}] {src} -> {tgt} ({t.get('mode', 'replace')})"


@dataclass
class PortSet:
    items: List[PortItem] = field(default_factory=list)
    name: str = "Mobile port"
    notes: str = ""
    sources: Dict[str, str] = field(default_factory=dict)

    def to_json(self) -> dict:
        return {"format": FORMAT, "version": VERSION, "name": self.name, "notes": self.notes,
                "sources": dict(self.sources), "items": [i.to_json() for i in self.items]}

    @classmethod
    def from_json(cls, d: dict) -> "PortSet":
        if d.get("format") != FORMAT:
            raise ValueError(f"not a port set (format={d.get('format')!r})")
        if int(d.get("version", 0)) > VERSION:
            raise ValueError(f"port set version {d.get('version')} is newer than this FFOracle ({VERSION})")
        return cls(items=[PortItem.from_json(x) for x in d.get("items", [])],
                   name=d.get("name", "Mobile port"), notes=d.get("notes", ""),
                   sources=dict(d.get("sources") or {}))

    def find(self, item_id: str) -> Optional[PortItem]:
        return next((i for i in self.items if i.id == item_id), None)

    def problems(self) -> List[str]:
        """Static checks (no game data needed)."""
        out = []
        seen = {}
        for it in self.items:
            if it.kind not in KINDS:
                out.append(f"{it.id}: unknown kind {it.kind!r}")
                continue
            mode = it.target.get("mode", "replace")
            if mode not in ("replace", "add"):
                out.append(f"{it.id}: target mode must be replace or add")
            if it.kind == "picture" and not it.target.get("stem"):
                out.append(f"{it.id}: picture items need target.stem (an Android image name)")
            if it.kind in ("weapons", "battle_ui"):
                if it.enabled:
                    if it.kind in seen:
                        out.append(f"{it.id}: a second {it.kind} item (only the last one is used)")
                    seen[it.kind] = it.id
                continue
            if it.kind == "effect":
                if it.target.get("bank") is None or (mode == "replace" and it.target.get("entry") is None):
                    out.append(f"{it.id}: effect items need target.bank (and target.entry to replace)")
            elif mode == "replace" and it.kind != "picture" and it.target.get("id") is None:
                out.append(f"{it.id}: replace needs target.id")
            key = target_stem(it) if it.kind != "effect" else (
                f"btlefc_sp {effect_target_label(it)}" if mode == "replace" else None)
            if it.enabled and key:
                if key in seen:
                    out.append(f"{it.id}: same target {key} as {seen[key]} (the later item wins)")
                seen[key] = it.id
        return out


def target_stem(it: PortItem) -> Optional[str]:
    """The Android file stem an item writes (None when an add-mode id is still to be picked)."""
    t = it.target
    if t.get("stem"):
        return t["stem"]
    fam = KINDS.get(it.kind, (None,))[0]
    if fam is None or t.get("id") is None:
        return None
    return f"{fam}{int(t['id'])}_{int(t.get('variant', 0))}"


def effect_target_label(it: PortItem) -> str:
    t = it.target
    e = t.get("entry")
    return f"{t.get('bank', '?')}:{'new' if e is None or t.get('mode') == 'add' else e}"


def effective_options(it: PortItem) -> dict:
    o = copy.deepcopy(DEFAULTS.get(it.kind, {}))
    o.update(it.options or {})
    return o


def load_portset(path) -> PortSet:
    path = Path(path)
    with path.open("r", encoding="utf-8") as f:
        portset = PortSet.from_json(json.load(f))
    for item in portset.items:
        if value := item.options.get("tileset_layout"):
            layout = Path(value)
            relative = path.parent / layout
            if not layout.is_absolute() and relative.is_file():
                item.options["tileset_layout"] = str(relative.resolve())
    return portset


def save_portset(ps: PortSet, path) -> None:
    """Write via a temp file + read-back check + replace (the project mount can short-write)."""
    path = Path(path)
    text = json.dumps(ps.to_json(), indent=1, ensure_ascii=False)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    if tmp.read_text(encoding="utf-8") != text:
        raise IOError(f"short write to {tmp}")
    os.replace(tmp, path)
