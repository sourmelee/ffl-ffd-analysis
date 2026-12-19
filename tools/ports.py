#!/usr/bin/env python3
"""Port Mobile assets into the Android data set, FFSeraph or FFSmith (ffd.ports).

Examples (paths are the user's own files; nothing here is shipped)::

    # what can be ported
    python tools/ports.py list --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --kind battle_bg

    # a starter port set: every Mobile monster of Chapter 3 replacing its Android model
    python tools/ports.py template --sp-dir ../Mobile/Scratchpads --kind monster --slot "Chapter 3" -o mobile_monsters.json

    # previews (Mobile | converted | Android original) without writing any game file
    python tools/ports.py preview mobile_monsters.json --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --out previews/

    # every battle effect of Gladiator Hall over its Android counterpart (Mobile look, Android timing)
    python tools/ports.py template --sp-dir ../Mobile/Scratchpads --kind effect --slot ChapterGladiatorHall -o effects.json

    # the battle UI: digits, cursors, status icons / overlays, window and gauge frames
    python tools/ports.py template --sp-dir ../Mobile/Scratchpads --jar ../Mobile/Final_Fantasy_Legends.jar --kind battle_ui -o ui.json

    # every weapon picture, the swing animations and the swing effects from Gladiator Hall
    python tools/ports.py template --sp-dir ../Mobile/Scratchpads --kind weapons --slot ChapterGladiatorHall -o weapons.json

    # every job sheet of the party (fldchr30-49, each member's palette file, + the _1 menu sheets)
    python tools/ports.py template --sp-dir ../Mobile/Scratchpads --raw-dir ../Android/raw_obb --kind character \
        --jobs --slot ChapterGladiatorHall -o party.json

    # the party battle spec: derivation, pose check of every job sheet, pose strips, rewrite the specs
    python tools/ports.py party --sp-dir ../Mobile/Scratchpads --raw-dir ../Android/raw_obb --slot ChapterGladiatorHall \
        --check --strips strips/ [--freelancer] [--write-specs]

    # build: a ported OBB, an FFSeraph folder and an FFSmith bundle
    python tools/ports.py build mobile_monsters.json --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb \
        --android out/main.obb --ffseraph out/ffseraph --ffseraph-base ../Android/proper_obb --ffsmith out/bundle
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from ffd.constants import SP_SLOTS                                   # noqa: E402
from ffd.ports.model import PortItem, PortSet, load_portset, save_portset, KINDS  # noqa: E402
from ffd.ports.sources import MobileSources, iter_assets             # noqa: E402
from ffd.ports.android import AndroidBase                             # noqa: E402
from ffd.ports import build as B                                      # noqa: E402


def slot_label(stem: str) -> str:
    """Chapter3 -> "Chapter 3" (the workbench slot names); other names stay as they are."""
    if stem in SP_SLOTS:
        return stem
    m = re.match(r"^Chapter\s*(\d+)$", stem)
    if m and f"Chapter {m.group(1)}" in SP_SLOTS:
        return f"Chapter {m.group(1)}"
    return stem


def _sp_paths(args, ps: PortSet = None) -> dict:
    out = {}
    if ps is not None:
        out.update({k: v for k, v in ps.sources.items() if v and Path(v).is_file()})
    if getattr(args, "sp_dir", None):
        for p in sorted(Path(args.sp_dir).glob("*.sp")):
            out.setdefault(slot_label(p.stem), str(p))
    for spec in getattr(args, "sp", None) or []:
        label, _, path = spec.partition("=")
        out[label] = path
    # Bind catalog and workbench names only when the loaded portset requests
    # them. Keep list/template labels and explicit overrides.
    if ps is not None:
        from ffd.ports.session import slot_label as workbench_label
        requested = {item.source.get("slot") for item in ps.items}
        for label, path in list(out.items()):
            alias = workbench_label(label)
            if alias in requested:
                out.setdefault(alias, path)
            stem = Path(path).stem
            if stem in requested and slot_label(stem) == label:
                out.setdefault(stem, path)
    return out


def _base(args) -> AndroidBase:
    if getattr(args, "obb", None):
        return AndroidBase.from_obb(args.obb, proper_dir=getattr(args, "proper", None))
    raw = getattr(args, "raw_dir", None)
    prop = getattr(args, "proper", None)
    if raw or prop:
        return AndroidBase.from_folders(raw, prop)
    return AndroidBase()


def _sources(args, base, ps=None) -> MobileSources:
    from ffd.ports.sources import jar_files
    files = base.raw if base.raw is not None else base.proper
    return MobileSources.from_paths(_sp_paths(args, ps), files, jar_files(getattr(args, "jar", None)))


def _ctx():
    try:
        from ffd.maps.mc_overrides import load_custom_palettes
        p = HERE.parent / "data" / "custom_palettes.json"
        return {"tileset_builds": load_custom_palettes(p) if p.exists() else None}
    except Exception:
        return {}


def cmd_list(args):
    base = _base(args)
    src = _sources(args, base)
    kinds = args.kind.split(",") if args.kind else list(KINDS)
    n = 0
    for kind, slot, pack, entry, pals in iter_assets(src, kinds):
        if args.slot and slot != args.slot:
            continue
        if kind == "effect":
            print(f"{kind:9s} {slot:20s} {pack:12s} {entry[0]}:{entry[1]:<4d} variants={pals}")
        elif kind == "weapons":
            print(f"{kind:9s} {slot:20s} {pack:12s} picture {entry:<3d} palettes={pals}")
        else:
            print(f"{kind:9s} {slot:20s} {pack:12s} {entry:4d}  palettes={pals}")
        n += 1
    print(f"{n} assets", file=sys.stderr)
    return 0


def cmd_template(args):
    base = _base(args)
    src = _sources(args, base)
    ps = PortSet(name=args.name or f"Mobile {args.kind}", sources=_sp_paths(args))
    fam = KINDS[args.kind][0]
    if args.kind == "effect":
        return _template_effects(args, base, src, ps)
    if args.kind == "battle_ui":
        if not src.jar:
            print("the battle UI needs the Mobile jar (--jar)", file=sys.stderr)
            return 2
        slots = [sl for sl in src.labels() if "btlanm.dat" in src.files(sl) and (not args.slot or sl == args.slot)]
        pick = next((sl for sl in slots if "gladiator" in sl.lower()), (slots or [None])[-1])
        ps.items.append(PortItem("battle_ui", {"slot": pick} if pick else {}, {"mode": "replace"}))
        save_portset(ps, args.output)
        print(f"1 item ({pick or 'no chapter: status overlays skipped'}) -> {args.output}")
        return 0
    if args.kind == "weapons":
        slots = [sl for sl in src.labels() if "btlanm.dat" in src.files(sl) and "bip.dat" in src.files(sl)
                 and (not args.slot or sl == args.slot)]
        if not slots:
            print("no Mobile source with bip.dat and btlanm.dat", file=sys.stderr)
            return 2
        # the last chapter by default: Gladiator Hall's item table is the one Android follows
        pick = next((sl for sl in slots if "gladiator" in sl.lower()), slots[-1])
        ps.items.append(PortItem("weapons", {"slot": pick}, {"mode": "replace"}))
        save_portset(ps, args.output)
        print(f"1 item ({pick}) -> {args.output}")
        return 0
    if args.kind == "character" and args.jobs:
        return _template_jobs(args, base, src, ps)
    for kind, slot, pack, entry, pals in iter_assets(src, [args.kind]):
        if args.slot and slot != args.slot:
            continue
        for pal in range(pals if args.all_palettes else 1):
            tgt = {"id": entry, "variant": pal, "mode": "replace"}
            if kind == "picture":
                tgt = {"stem": f"{fam or 'mobile'}_{Path(pack).stem}{entry}_{pal}", "mode": "add"}
            ps.items.append(PortItem(kind, {"slot": slot, "pack": pack, "entry": entry, "palette": pal}, tgt))
    save_portset(ps, args.output)
    print(f"{len(ps.items)} items -> {args.output}")
    return 0


def _job_ports(args, base, src):
    """(slot, [JobPort]) for the chosen (default: Gladiator Hall / last) chapter."""
    from ffd.sprites import battle_spec as BS
    ab, cs = base.file("boot_data.dat"), base.file("chara_set.dat")
    if ab is None or cs is None:
        raise SystemExit("job sheets need boot_data.dat and chara_set.dat in the Android base")
    slots = [sl for sl in src.labels() if all(n in src.files(sl) for n in ("chpk.dat", "btlanm.dat", "boot_data.dat"))
             and (not args.slot or sl == args.slot)]
    if not slots:
        raise SystemExit("no Mobile source with chpk.dat, btlanm.dat and boot_data.dat")
    slot = next((sl for sl in slots if "gladiator" in sl.lower()), slots[-1])
    return slot, BS.job_ports(src.files(slot)["boot_data.dat"], ab, BS.palette_members(cs), base.stems() or None)


def _template_jobs(args, base, src, ps):
    slot, ports = _job_ports(args, base, src)
    for jp in ports:
        ps.items.append(PortItem("character", {"slot": slot, "pack": "chpk.dat", "entry": jp.mobile_model,
                                               "palette": jp.palette},
                                 {"mode": "replace", "id": jp.android_model, "variant": jp.palette},
                                 note=f"{jp.name} / {jp.character}"))
    save_portset(ps, args.output)
    print(f"{len(ps.items)} job sheets ({slot}) -> {args.output}")
    return 0


def cmd_party(args):
    """Derive the job-sheet battle spec and check every job sheet against Mobile."""
    import json
    from collections import Counter
    from ffd.sprites import battle_spec as BS
    base = _base(args)
    src = _sources(args, base)
    slot, ports = _job_ports(args, base, src)
    files = src.files(slot)
    anm = base.file("btlanm_sp.dat")
    if anm is None:
        print("needs btlanm_sp.dat in the Android base", file=sys.stderr)
        return 2
    mappings = HERE.parent / "ffd" / "sprites" / "mappings"
    olds = []
    for n in (BS.JOB_SPEC, BS.MENU_SPEC):
        try:
            olds.append(json.loads((mappings / n).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            olds.append(None)
    battle, menu, ders = BS.default_specs(files["btlanm.dat"], anm, olds[0], olds[1])
    for d in ders:
        print(f"btlanm 0:{d.mobile_entry} -> btlanm_sp 0:{d.android_entry}: "
              f"{sum(1 for c in d.choices.values() if c.source)} rectangles painted")
        for n in d.notes + d.unpaired:
            print(f"  {n}")
    if args.write_specs:
        for n, sp in ((BS.JOB_SPEC, battle), (BS.MENU_SPEC, menu)):
            (mappings / n).write_text(json.dumps(sp, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"wrote {mappings / n}")
    if args.check or args.strips:
        mob = BS.mobile_record(files["btlanm.dat"], BS.JOB_RECORD)
        rec = BS.android_record(anm, BS.JOB_RECORD)
        der = ders[0]
        out = Path(args.strips) if args.strips else None
        if out:
            out.mkdir(parents=True, exist_ok=True)
        bad, keys, done = Counter(), 0, set()
        for jp in ports:
            if (jp.mobile_model, jp.palette) in done:
                continue
            done.add((jp.mobile_model, jp.palette))
            ms = src.image(slot, "chpk.dat", jp.mobile_model, jp.palette)
            if ms is None:
                print(f"  chpk {jp.mobile_model}: none in {slot}")
                continue
            ms = ms.convert("RGBA")
            conv = BS.convert_sheet(ms, der)
            diff = BS.compare(mob, rec, ms, conv)
            keys += len(diff)
            marks = {(a, k) for a, k, d in diff if d}
            for m in marks:
                bad[m] += 1
            if out:
                orig = base.original_image(jp.stem)
                rows = [("converted", conv)] + ([("Android", orig)] if orig is not None else [])
                BS.pose_strip(mob, rec, ms, rows, marks=marks).save(out / f"{jp.stem}.png")
        print(f"{len(done)} Mobile sheets, {keys} keys; differing: "
              + (", ".join(f"{a}.{k} x{n}" for (a, k), n in sorted(bad.items())) or "none"))
    if args.freelancer:
        _freelancer_check(base, src, slot, files, anm, mappings)
    return 0


def _freelancer_check(base, src, slot, files, anm, mappings):
    """The members' own sheets through their field spec, drawn by each Freelancer record
    (0, 2-5 exist on Mobile): which keys pose unlike Mobile."""
    from ffd.animation.parser import parse_field_anm
    from ffd.characters.parser import parse_chara_set_android
    from ffd.sprites import battle_spec as BS
    from ffd.sprites.mobile_to_android import convert_mobile_sheet_to_android, load_mapping_spec
    fa, cs = base.file("field_anm.dat"), base.file("chara_set.dat")
    if fa is None:
        print("--freelancer needs field_anm.dat in the Android base", file=sys.stderr)
        return
    ents = parse_field_anm(fa)
    sheets = sorted({r["f186"] for r in parse_chara_set_android(cs) if r and r.get("job") == 1})
    for m in sheets:
        ms = src.image(slot, "chpk.dat", m, 0)
        if ms is None:
            continue
        ms = ms.convert("RGBA")
        name = {2: "character_frog.json", 4: "character_mini.json"}.get(m, "character_main.json")
        spec = load_mapping_spec(str(mappings / name))
        conv = convert_mobile_sheet_to_android(ms, ents[spec["android_target"].get("field_anm_entry", 1)], spec)
        for r in (0, 2, 3, 4, 5):
            mob, rec = BS.mobile_record(files["btlanm.dat"], r), BS.android_record(anm, r)
            if mob is None or rec is None:
                continue
            bad = [f"{a}.{k}" for a, k, d in BS.compare(mob, rec, ms, conv.convert("RGBA")) if d]
            print(f"chpk {m} ({name}) record {r}: " + (", ".join(bad) or "all keys like Mobile"))


def _template_effects(args, base, src, ps):
    """Every Android effect a Mobile effect of the slot pairs with (same id, or the Mobile
    record + palette the same spell plays: ffd.ports.effects.effect_pairs)."""
    from ffd.effects.archive import Archive
    from ffd.ports import effects as PE
    efc = base.file("btlefc_sp.dat")
    if efc is None:
        print("effects need btlefc_sp.dat in the Android base (--obb / --raw-dir)", file=sys.stderr)
        return 2
    arc = Archive(efc)
    for slot in src.labels():
        if args.slot and slot != args.slot:
            continue
        files = src.files(slot)
        mobile = {(b, e) for b, e, _n in src.effects(slot)}
        if not mobile:
            continue
        pairs = PE.effect_pairs(files["boot_data.dat"], base.file("boot_data.dat")) \
            if files.get("boot_data.dat") and base.file("boot_data.dat") else {}
        for b in range(arc.bank_count()):
            for e in range(arc.entry_count(b)):
                mb, me, mv = PE.mobile_source_for(pairs, b, e)
                if (mb, me) in mobile:
                    ps.items.append(PortItem("effect", {"slot": slot, "bank": mb, "entry": me, "variant": mv},
                                             {"bank": b, "entry": e, "mode": "replace"}))
        if not args.slot:
            break                                   # one source is enough for a template
    save_portset(ps, args.output)
    print(f"{len(ps.items)} items -> {args.output}")
    return 0


def cmd_preview(args):
    from PIL import Image
    ps = load_portset(args.portset)
    if args.include_disabled:
        # This portset exists only for this preview. Never save the flags.
        for item in ps.items:
            item.enabled = True
    base = _base(args)
    src = _sources(args, base, ps)
    p = B.plan(ps, src, base, _ctx(), log=print)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for c in p.converted:
        panes = [c.source_image, c.image, base.original_image(c.stem)]
        panes = [x for x in panes if x is not None]
        w = sum(x.width for x in panes) + 8 * (len(panes) - 1)
        h = max(x.height for x in panes)
        can = Image.new("RGBA", (w, h), (48, 48, 56, 255))
        x = 0
        for im in panes:
            can.alpha_composite(im.convert("RGBA"), (x, 0))
            x += im.width + 8
        can.save(out / f"{c.item_id}_{c.stem}.png")
    if p.effects:
        from ffd.ports import effects as PE
        conv = PE.OverlayAssets(p.raw, PE.BaseAssets(base))
        orig = PE.BaseAssets(base)
        for iid, r in p.effects:
            it = ps.find(iid)
            s = it.source
            tr = PE.trace_effect(src.files(s["slot"]), int(s["bank"]), int(s["entry"]), int(s.get("variant", -1)),
                                 render=True)
            step = max(1, tr.length // args.frames)
            rows = PE.preview(tr, conv, r.target, len(r.conversion.kept_layers),
                              orig if it.target.get("mode") == "replace" else None,
                              frames=range(0, tr.length, step))
            PE.contact_sheet(rows).save(out / f"{iid}_effect_{r.target[0]}_{r.target[1]}.png")
    if p.ui is not None:
        from ffd.ports import battle_ui as BU
        iid, u = p.ui
        for stem, im in u.sheets.items():
            orig = base.original_image(stem)
            if orig is not None:
                BU.sheet_preview(orig, im).save(out / f"{iid}_{stem}.png")
    if p.weapons is not None:
        from ffd.ports import weapons as PW
        iid, w = p.weapons
        PW.texture_sheet(w, base.original_image).save(out / f"{iid}_weapons.png")
        it = ps.find(iid)
        files = src.files(it.source["slot"])
        conv = PW.preview_assets(p, base)
        for tgt, r in w.swings:
            if isinstance(r, str):
                continue
            rows = PW.swing_preview(files, base, r, conv, frames_max=args.frames)
            if rows:
                from ffd.ports import effects as PE
                PE.contact_sheet(rows).save(out / f"{iid}_swing_{tgt[0]}_{tgt[1]}.png")
    print("\n".join(p.report()))
    return 1 if p.errors else 0


def cmd_build(args):
    ps = load_portset(args.portset)
    base = _base(args)
    src = _sources(args, base, ps)
    p = B.plan(ps, src, base, _ctx(), log=print)
    print("\n".join(p.report()))
    if p.errors and not args.keep_going:
        print("errors above; nothing written (use --keep-going to write the rest)", file=sys.stderr)
        return 1
    if args.android:
        if not args.obb:
            print("--android needs --obb (the base main.obb)", file=sys.stderr)
            return 2
        B.write_obb(p, args.obb, args.android, log=print)
    if args.ffseraph:
        B.write_ffseraph(p, args.ffseraph, base_dir=args.ffseraph_base, log=print)
    if args.ffsmith:
        proper = base.proper
        if proper is None:
            print("--ffsmith needs extracted files (--proper DIR) or --obb", file=sys.stderr)
            return 2
        B.bake_ffsmith(p, proper, args.ffsmith, log=print)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--sp-dir", help="folder of Mobile .sp scratchpads (labels from file names)")
        p.add_argument("--sp", action="append", help='LABEL=path.sp (repeatable), e.g. "Chapter 3=..."')
        p.add_argument("--obb", help="the Android main.obb (raw entries + metadata)")
        p.add_argument("--raw-dir", help="a raw OBB extraction folder (instead of --obb)")
        p.add_argument("--proper", help="an extracted proper_obb folder")
        p.add_argument("--jar", help="the Mobile jar (battle UI bitmaps; default $FFL_MOBILE_JAR or "
                                     "<project>/Mobile/Final_Fantasy_Legends.jar)")
    l = sub.add_parser("list"); common(l)
    l.add_argument("--kind", help=",".join(KINDS)); l.add_argument("--slot")
    t = sub.add_parser("template"); common(t)
    t.add_argument("--kind", required=True, choices=list(KINDS)); t.add_argument("--slot")
    t.add_argument("--all-palettes", action="store_true"); t.add_argument("--name")
    t.add_argument("--jobs", action="store_true", help="with --kind character: every job sheet of the party "
                                                         "(needs boot_data.dat and chara_set.dat in the base)")
    t.add_argument("-o", "--output", required=True)
    pv = sub.add_parser("preview"); common(pv)
    pv.add_argument("portset"); pv.add_argument("--out", required=True)
    pv.add_argument("--include-disabled", action="store_true",
                    help="preview disabled drafts too, leaving the portset unchanged")
    pv.add_argument("--frames", type=int, default=12, help="frames per effect contact sheet")
    b = sub.add_parser("build"); common(b)
    b.add_argument("portset")
    b.add_argument("--android", help="write the ported OBB here (needs --obb)")
    b.add_argument("--ffseraph", help="write an FFSeraph data folder here")
    b.add_argument("--ffseraph-base", help="extracted proper_obb folder to copy under the port")
    b.add_argument("--ffsmith", help="bake an FFSmith bundle here")
    b.add_argument("--keep-going", action="store_true")
    pa = sub.add_parser("party"); common(pa)
    pa.add_argument("--slot"); pa.add_argument("--check", action="store_true", help="pose-check every job sheet")
    pa.add_argument("--strips", help="write one pose strip per job sheet here")
    pa.add_argument("--write-specs", action="store_true", help="rewrite character_battle(_menu).json")
    pa.add_argument("--freelancer", action="store_true",
                    help="also check the members' own sheets (field specs) against records 0, 2-5")
    args = ap.parse_args(argv)
    return {"list": cmd_list, "template": cmd_template, "preview": cmd_preview, "build": cmd_build,
            "party": cmd_party}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
