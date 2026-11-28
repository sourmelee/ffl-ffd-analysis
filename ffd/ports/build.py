"""Apply a port set: convert every item, then write the Android OBB, an FFSeraph folder
or an FFSmith bundle.

:func:`plan` converts the enabled items in order (a later item for the same target
wins), picks ids for add-mode items (the smallest free id of the family; monster
models stay below 512, the party-sheet namespace) and collects reference patches
(add-mode monsters rewire the chosen monster records, ``target.rewire``).  The result
is two name -> bytes overlays: ``raw`` (OBB entry names, what the game reads) and
``proper`` (extracted names, what ``proper_obb`` folders and FFSmith's baker read).

Writers:

* :func:`write_obb` — the base ``main.obb`` with the raw overlay (``dict_to_obb``),
  re-read afterwards to confirm every written entry;
* :func:`write_ffseraph` — a merged copy of an extracted folder (or only the changed
  files); changed images are written as the raw container *and* as PNG, because FFSeraph
  looks for ``stem.dat`` before ``stem.png`` and the raw form keeps the logical size and
  filter bit;
* :func:`bake_ffsmith` — ``ffd.android_export.ffsmith_bake.bake`` over the merged
  proper files.
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .android import AndroidBase, monsters_using, patch_monster_models, MONSTER_MODEL_LIMIT
from .convert import Converted, PixelMismatch, convert_item
from .model import KINDS, PortSet, target_stem

Log = Optional[Callable[[str], None]]


@dataclass
class Plan:
    converted: List[Converted] = field(default_factory=list)
    raw: Dict[str, bytes] = field(default_factory=dict)
    proper: Dict[str, bytes] = field(default_factory=dict)
    stems: Dict[str, str] = field(default_factory=dict)        # item id -> stem written
    rewired: Dict[int, tuple] = field(default_factory=dict)    # monster id -> (model, variant)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    effects: List[tuple] = field(default_factory=list)          # (item id, EffectPortResult)
    weapons: Optional[tuple] = None                             # (item id, WeaponPortResult)
    ui: Optional[tuple] = None                                  # (item id, UIPortResult)

    def report(self) -> List[str]:
        out = []
        for c in self.converted:
            n = f" — {'; '.join(c.notes)}" if c.notes else ""
            out.append(f"{c.item_id}: {c.kind} -> {c.stem} [{c.container} filter {c.filter} "
                       f"{c.image.width}x{c.image.height} logical {c.logical[0]}x{c.logical[1]}]{n}")
        for iid, r in self.effects:
            c = r.conversion
            n = f" — {'; '.join(c.notes)}" if c.notes else ""
            out.append(f"{iid}: effect {c.trace.bank}:{c.trace.entry} -> btlefc_sp {r.target[0]}:{r.target[1]} "
                       f"[{len(c.mobile_layers)} Mobile layers, {len(c.kept_layers)} Android layers kept, "
                       f"btlanm_sp 4:{sorted(r.anim_entries.values())}, {c.record.duration} ticks]{n}")
        if self.weapons is not None:
            iid, w = self.weapons
            hows = {}
            for t in w.textures.values():
                hows[t.how] = hows.get(t.how, 0) + 1
            out.append(f"{iid}: weapons -> {len(w.textures)} efcimg0 pictures "
                       f"({', '.join(f'{n} {h}' for h, n in sorted(hows.items()))}), "
                       f"btlanm_sp 2:{sorted(w.layouts)}")
            for n in w.notes:
                out.append(f"{iid}:   {n}")
            for tgt, r in w.swings:
                if isinstance(r, str):
                    out.append(f"{iid}:   swing effect {tgt[0]}:{tgt[1]} kept (Android, Mobile art): {r}")
                else:
                    c = r.conversion
                    out.append(f"{iid}:   swing effect {c.trace.bank}:{c.trace.entry} -> btlefc_sp {tgt[0]}:{tgt[1]}")
        if self.ui is not None:
            iid, u = self.ui
            groups = sorted({pc.group for pc in u.pieces} | ({"status"} if u.status is not None else set()))
            out.append(f"{iid}: battle UI -> {', '.join(sorted(u.sheets)) or 'no sheet'}"
                       f"{' + sysanm.dat' if u.sysanm else ''} [{', '.join(groups)}; {len(u.pieces)} pictures"
                       f"{', status overlays rebuilt' if u.status is not None else ''}]")
            for n in u.notes:
                out.append(f"{iid}:   {n}")
        for mid, (m, v) in sorted(self.rewired.items()):
            out.append(f"monster {mid} -> mon{m}_{v}")
        out += [f"WARNING {w}" for w in self.warnings]
        out += [f"ERROR {e}" for e in self.errors]
        return out


def plan(ps: PortSet, sources, base: AndroidBase, ctx: Optional[dict] = None, log: Log = None,
         strict: bool = False) -> Plan:
    log = log or (lambda s: None)
    p = Plan()
    p.warnings += ps.problems()
    taken: Dict[str, set] = {}
    effect_items = []
    weapons_item = ui_item = None
    for it in ps.items:
        if not it.enabled:
            continue
        if it.kind == "effect":
            effect_items.append(it)
            continue
        if it.kind == "weapons":
            weapons_item = it                        # the last one wins (problems() warns)
            continue
        if it.kind == "battle_ui":
            ui_item = it
            continue
        fam = KINDS.get(it.kind, (None,))[0]
        stem = target_stem(it)
        mode = it.target.get("mode", "replace")
        try:
            if stem is None and mode == "add" and fam:
                start = int(it.target.get("start", 0))
                new_id = base.free_id(fam, taken.setdefault(fam, set()), start=start)
                taken[fam].add(new_id)
                stem = f"{fam}{new_id}_{int(it.target.get('variant', 0))}"
            elif stem is None:
                raise ValueError("no target")
            if mode == "replace" and it.kind != "picture" and stem not in base.stems() and base.names():
                p.warnings.append(f"{it.id}: {stem} does not exist in the Android base (written as a new file)")
            c = convert_item(it, sources, base, ctx, stem=stem)
        except PixelMismatch as error:
            if strict:
                raise
            p.warnings.append(f"{it.id}: {error}")
            log("WARNING " + p.warnings[-1])
            continue
        except Exception as e:                       # one bad item must not sink the batch
            msg = f"{it.id} ({it.label()}): {e}"
            if strict:
                raise
            p.errors.append(msg)
            log("ERROR " + msg)
            continue
        p.converted.append(c)
        p.stems[it.id] = stem
        p.raw[base.raw_name(stem)] = c.raw
        p.proper[base.proper_name(stem)] = c.proper
        log(f"{it.id}: {stem} ({c.container}, {c.image.width}x{c.image.height})")
        for x in c.extra:                            # companion files (a job sheet's menu sheet)
            p.converted.append(x)
            p.raw[base.raw_name(x.stem)] = x.raw
            p.proper[base.proper_name(x.stem)] = x.proper
            log(f"{it.id}: {x.stem} ({x.container}, {x.image.width}x{x.image.height})")
        if it.kind == "monster" and mode == "add":
            from .android import split_stem
            _f, model, var = split_stem(stem)
            if model >= MONSTER_MODEL_LIMIT:
                p.errors.append(f"{it.id}: monster model {model} >= {MONSTER_MODEL_LIMIT} (party-sheet namespace)")
            for mid in it.target.get("rewire") or []:
                p.rewired[int(mid)] = (model, var)
    if effect_items or weapons_item is not None:
        _plan_effects(p, effect_items, sources, base, log, strict, weapons_item)
    if ui_item is not None:
        _plan_battle_ui(p, ui_item, sources, base, log, strict)
    if p.rewired:
        boot = base.file("boot_data.dat")
        if boot is None:
            p.errors.append("monster rewiring needs boot_data.dat in the Android base")
        else:
            try:
                nb = patch_monster_models(boot, p.rewired)
                p.raw["boot_data.dat"] = nb
                p.proper["boot_data.dat"] = nb
            except Exception as e:
                p.errors.append(f"monster rewiring: {e}")
    return p


def _plan_effects(p: Plan, items, sources, base: AndroidBase, log, strict: bool, weapons_item=None) -> None:
    """Battle effects: every item edits the same two archives (``ffd.ports.effects``).  The
    weapon port goes first (swing animations), so the effects converted after it draw their
    Mobile weapon layers over the new animations; its swing effects come last and skip the
    targets an effect item already wrote."""
    from .effects import EffectPorter, trace_effect, TEX_GROUP
    from .convert import encode, png_bytes, _clean_transparent
    from .model import effective_options
    efc, anm = base.file("btlefc_sp.dat"), base.file("btlanm_sp.dat")
    if efc is None or anm is None:
        p.errors.append("battle effects need btlefc_sp.dat and btlanm_sp.dat in the Android base")
        return
    pat = re.compile(rf"^efcimg{TEX_GROUP}_(\d+)_\d+$")
    taken = {int(m.group(1)) for m in map(pat.match, base.stems()) if m}
    porter = EffectPorter(efc, anm, taken_textures=taken)
    wres = None
    weapon_options = effective_options(weapons_item) if weapons_item is not None else {}
    if weapons_item is not None:
        from .weapons import port_weapons
        it = weapons_item
        try:
            files = sources.files(it.source["slot"])
            wres = port_weapons(porter, files, base.stems(), base.file("boot_data.dat"), base.original_image,
                                animations=weapon_options["animations"])
            p.weapons = (it.id, wres)
            p.stems[it.id] = "efcimg0_*" + (" + btlanm_sp 2:*" if wres.layouts else "")
            log(f"{it.id}: weapons -> {len(wres.textures)} pictures, swing animations {sorted(wres.layouts)}")
        except Exception as e:
            msg = f"{it.id} ({it.label()}): {e}"
            if strict:
                raise
            p.errors.append(msg)
            log("ERROR " + msg)
            weapons_item = None
    done = set()
    for it in items:
        s, t, o = it.source, it.target, effective_options(it)
        try:
            files = sources.files(s["slot"])
            tr = trace_effect(files, int(s["bank"]), int(s["entry"]), int(s.get("variant", -1)),
                              monster=o.get("monster"))
            if t.get("mode") == "add" or t.get("entry") is None:
                target = (int(t["bank"]), porter.efc.entry_count(int(t["bank"])))
            else:
                target = (int(t["bank"]), int(t["entry"]))
            r = porter.port(tr, s["slot"], target, keep=tuple(o.get("keep") or ()),
                            keep_variants=o.get("keep_variants", "auto"), smooth=bool(o.get("smooth", False)))
        except Exception as e:
            msg = f"{it.id} ({it.label()}): {e}"
            if strict:
                raise
            p.errors.append(msg)
            log("ERROR " + msg)
            continue
        p.effects.append((it.id, r))
        done.add(tuple(r.target))
        p.stems[it.id] = f"btlefc_sp {r.target[0]}:{r.target[1]}"
        log(f"{it.id}: effect {s['bank']}:{s['entry']} -> btlefc_sp {r.target[0]}:{r.target[1]}")
    if weapons_item is not None and weapon_options["animations"] and weapon_options["swings"]:
        from .weapons import port_swings
        it = weapons_item
        wres.swings = port_swings(porter, sources.files(it.source["slot"]), it.source["slot"],
                                  base.file("boot_data.dat"), skip=done,
                                  log=lambda t, r: log(f"{it.id}: swing effect {t[0]}:{t[1]}"
                                                       f"{'' if not isinstance(r, str) else ' kept: ' + r}"))
    if not p.effects and wres is None:
        return
    for name, v in porter.files().items():
        if isinstance(v, (bytes, bytearray)):
            if weapons_item is not None and not weapon_options["animations"] and not p.effects:
                continue
            p.raw[name] = bytes(v)
            p.proper[name] = bytes(v)
        else:
            raw, _cont, _notes = encode(v, "ICP", 1, v.size)
            p.raw[name + ".dat"] = raw                   # efcimg{g}_{e}_{v}.dat (ReadPackBufferImage)
            p.proper[base.proper_name(name)] = png_bytes(_clean_transparent(v))
    log(f"effects: {len(p.effects)} records, {len(porter.textures.images)} new textures"
        + (f", {len(porter.weapon_textures)} weapon pictures" if porter.weapon_textures else ""))


def _plan_battle_ui(p: Plan, it, sources, base: AndroidBase, log, strict: bool) -> None:
    """The battle UI (``ffd.ports.battle_ui``): the two UI sheets in their own containers
    (header filter and logical size kept; ICP falls back to INP past 256 colours) and
    ``sysanm.dat``."""
    from .battle_ui import port_battle_ui, SHEETS
    from .android import container_meta
    from .convert import encode, png_bytes, _clean_transparent
    from .model import effective_options
    try:
        sheets = {}
        for k, stem in SHEETS.items():
            im = base.original_image(stem)
            if im is None:
                raise LookupError(f"the Android base has no {stem}")
            sheets[k] = im
        sa = base.file("sysanm.dat")
        if sa is None:
            raise LookupError("the Android base has no sysanm.dat")
        files = sources.files(it.source["slot"]) if it.source.get("slot") else {}
        res = port_battle_ui(sources.jar, sheets, sa, files.get("btlanm.dat"),
                             effective_options(it).get("groups") or ())
    except Exception as e:
        msg = f"{it.id} ({it.label()}): {e}"
        if strict:
            raise
        p.errors.append(msg)
        log("ERROR " + msg)
        return
    for stem, im in res.sheets.items():
        meta = container_meta(base.original_raw(stem) or b"")
        cont = meta.get("container") if meta.get("container") in ("ICP", "INP", "PNG") else "INP"
        raw, used, notes = encode(im, cont, meta.get("filter", 0), meta.get("logical") or im.size)
        res.notes += [f"{stem}: {n}" for n in notes]
        p.raw[base.raw_name(stem)] = raw
        p.proper[base.proper_name(stem)] = png_bytes(_clean_transparent(im))
    if res.sysanm is not None:
        p.raw["sysanm.dat"] = res.sysanm
        p.proper["sysanm.dat"] = res.sysanm
    p.ui = (it.id, res)
    p.stems[it.id] = " + ".join(list(res.sheets) + (["sysanm.dat"] if res.sysanm else []))
    log(f"{it.id}: battle UI -> {p.stems[it.id]}")


def rewire_candidates(base: AndroidBase, model: int, variant: int) -> list:
    """Monster ids whose record shows ``mon{model}_{variant}`` (the default rewire list)."""
    boot = base.file("boot_data.dat")
    return monsters_using(boot, model, variant) if boot else []


# ---- writers ------------------------------------------------------------------------

class Overlay(Mapping):
    """``base`` with ``changes`` on top (name -> bytes), read lazily."""

    def __init__(self, base: Mapping, changes: Mapping):
        self.base, self.changes = base, changes

    def __getitem__(self, k):
        if k in self.changes:
            return self.changes[k]
        return self.base[k]

    def __iter__(self):
        seen = set()
        for k in self.base:
            seen.add(k)
            yield k
        for k in self.changes:
            if k not in seen:
                yield k

    def __len__(self):
        return len(set(self.base) | set(self.changes))

    def __contains__(self, k):
        return k in self.changes or k in self.base


def write_obb(p: Plan, base_obb, out_path, log: Log = None) -> dict:
    """Repack the base ``main.obb`` with the raw overlay; verify by reading it back."""
    from ..containers.obb import load_obb_as_dict, dict_to_obb
    log = log or (lambda s: None)
    base_obb, out_path = Path(base_obb), Path(out_path)
    if base_obb.resolve() == out_path.resolve():
        raise ValueError("write the ported OBB to a new file (the base must stay untouched)")
    raw = load_obb_as_dict(base_obb, mode="raw")
    added = [n for n in p.raw if n not in raw]
    merged = dict(raw)
    merged.update(p.raw)
    log(f"packing {len(merged)} entries ({len(p.raw) - len(added)} replaced, {len(added)} added)")
    size = dict_to_obb(merged, out_path)
    back = load_obb_as_dict(out_path, mode="raw")
    bad = [n for n, b in p.raw.items() if back.get(n) != b]
    if len(back) != len(merged) or bad:
        raise IOError(f"verification failed: {len(back)}/{len(merged)} entries, mismatched {bad[:5]}")
    log(f"wrote {out_path} ({size} bytes), verified {len(p.raw)} ported entries")
    return {"path": str(out_path), "size": size, "entries": len(merged), "replaced": len(p.raw) - len(added),
            "added": added}


def write_ffseraph(p: Plan, out_dir, base_dir=None, raw_images: bool = True, log: Log = None) -> dict:
    """A folder FFSeraph can run on: a copy of ``base_dir`` (an extracted proper_obb) with
    the port applied, or only the changed files when ``base_dir`` is None."""
    log = log or (lambda s: None)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    copied = 0
    if base_dir is not None:
        base_dir = Path(base_dir)
        if base_dir.resolve() == out.resolve():
            raise ValueError("write FFSeraph's folder somewhere new (the base folder must stay untouched)")
        for f in base_dir.iterdir():
            if f.is_file():
                shutil.copy2(f, out / f.name)
                copied += 1
        log(f"copied {copied} base files from {base_dir}")
    written = []
    for name, data in p.proper.items():
        (out / name).write_bytes(data)
        written.append(name)
    if raw_images:
        for name, data in p.raw.items():
            if name.endswith(".dat") and name not in p.proper:
                (out / name).write_bytes(data)
                written.append(name)
    bad = [n for n in written if (out / n).stat().st_size != len(p.proper.get(n, p.raw.get(n, b"")))]
    if bad:
        raise IOError(f"short writes: {bad[:5]}")
    log(f"wrote {len(written)} ported files to {out}")
    return {"path": str(out), "copied": copied, "written": written}


def bake_ffsmith(p: Plan, base_proper: Mapping, out_dir, log: Log = None, **kw) -> dict:
    """Bake an FFSmith bundle from the base proper files with the port on top."""
    from ..android_export.ffsmith_bake import bake
    log = log or (lambda s: None)
    files = Overlay(base_proper, p.proper)
    log(f"baking FFSmith bundle into {out_dir} ({len(p.proper)} ported files)")
    res = bake(out_dir=str(out_dir), src_files=files, **kw)
    return {"path": str(out_dir), "result": res}
