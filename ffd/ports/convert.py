"""Mobile asset -> Android-format image: placement ("how") and container encoding.

Placement (:func:`place`), in order:

1. ``crop``: ``none`` keeps the Mobile picture as stored (tile-padded, its own origin);
   ``content`` trims transparent margins first.
2. ``scale``: a whole number, nearest neighbour (the only resampling pixel art gets).
3. ``canvas``: ``own`` = the scaled size; ``pow2`` = the next power of two per axis
   (ICP textures are always power-of-two); ``android`` = the size of the Android
   original being replaced (``canvas_size`` when there is none); ``custom`` =
   ``canvas_size``.
4. position: ``h_align`` left / center / right, ``v_align`` top / center / bottom, then
   ``offset`` (x, y).  Whatever does not fit is clipped.
5. ``fill`` of the uncovered canvas: ``none`` (transparent), ``color`` (``fill_color``),
   ``edge`` (repeat the border pixels), ``wrap`` (tile the picture), ``mirror`` (tile with
   alternating mirrored copies).  All of them copy whole pixels.
6. ``logical`` (the ICP drawn size): ``content`` = from the origin to the right / bottom
   edge of the non-transparent pixels, ``canvas``, ``original`` (the replaced file's), or
   an explicit ``[w, h]``.

Encoding (:func:`encode`): ``ICP`` (paletted, <= 256 colours, header filter + logical
size, power-of-two physical size), ``INP`` (``"INP" + filter`` + RGBA PNG) or plain
``PNG``; ``auto`` keeps the replaced file's container (family default otherwise).
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image

from .android import AndroidBase, family_of, FAMILY_DEFAULTS
from .model import PortItem, effective_options, target_stem, KINDS


@dataclass
class Converted:
    item_id: str
    kind: str
    stem: str
    image: Image.Image                 # final canvas (RGBA)
    logical: Tuple[int, int]
    container: str
    filter: int
    raw: bytes                         # what the OBB entry holds
    proper: bytes                      # what an extracted folder holds (PNG)
    source_image: Optional[Image.Image] = None   # the Mobile picture before placement
    notes: List[str] = field(default_factory=list)
    extra: List["Converted"] = field(default_factory=list)   # companion files (menu sheets)


def _pow2(n: int) -> int:
    p = 1
    while p < n:
        p <<= 1
    return p


def scale_nn(img: Image.Image, k: int) -> Image.Image:
    k = int(k)
    if k < 1:
        raise ValueError("scale must be a whole number >= 1")
    return img if k == 1 else img.resize((img.width * k, img.height * k), Image.NEAREST)


def place(img: Image.Image, opts: dict, android_size: Optional[Tuple[int, int]] = None
          ) -> Tuple[Image.Image, Tuple[int, int], Tuple[int, int]]:
    """Scale and position a picture on its Android canvas.

    Returns (canvas, (x, y) where the picture's top-left landed, content logical size)."""
    src = img.convert("RGBA")
    if opts.get("crop") == "content":
        bb = src.getbbox()
        if bb:
            src = src.crop(bb)
    sc = scale_nn(src, int(opts.get("scale", 1)))
    mode = opts.get("canvas", "own")
    if mode == "own":
        cw, ch = sc.size
    elif mode == "pow2":
        cw, ch = _pow2(sc.width), _pow2(sc.height)
    elif mode == "android":
        cw, ch = tuple(android_size or opts.get("canvas_size") or sc.size)
    elif mode == "custom":
        cw, ch = tuple(opts.get("canvas_size") or sc.size)
    else:
        raise ValueError(f"unknown canvas mode {mode!r}")
    ha, va = opts.get("h_align", "left"), opts.get("v_align", "top")
    x = {"left": 0, "center": (cw - sc.width) // 2, "right": cw - sc.width}[ha]
    y = {"top": 0, "center": (ch - sc.height) // 2, "bottom": ch - sc.height}[va]
    ox, oy = (opts.get("offset") or [0, 0])[:2]
    x, y = x + int(ox), y + int(oy)
    fill = opts.get("fill", "none")
    if fill == "color":
        canvas = Image.new("RGBA", (cw, ch), tuple(opts.get("fill_color") or (0, 0, 0, 255)))
    elif fill in ("wrap", "mirror", "edge"):
        canvas = _filled(sc, (cw, ch), x, y, fill)
    else:
        canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    _paste(canvas, sc, x, y)
    bb = canvas.getbbox()
    logical = (bb[2], bb[3]) if bb else (cw, ch)
    return canvas, (x, y), logical


def _paste(canvas: Image.Image, img: Image.Image, x: int, y: int) -> None:
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(canvas.width, x + img.width), min(canvas.height, y + img.height)
    if x0 < x1 and y0 < y1:
        canvas.alpha_composite(img.crop((x0 - x, y0 - y, x1 - x, y1 - y)), (x0, y0))


def _filled(img: Image.Image, size, x: int, y: int, mode: str) -> Image.Image:
    """A canvas covered by copies of ``img`` (whole pixels only)."""
    cw, ch = size
    w, h = img.size
    if mode == "edge":
        # clamp every canvas coordinate into the picture: rows/columns repeat
        xs = [min(max(i - x, 0), w - 1) for i in range(cw)]
        ys = [min(max(j - y, 0), h - 1) for j in range(ch)]
        return _remap(img, xs, ys)
    if mode == "wrap":
        xs = [(i - x) % w for i in range(cw)]
        ys = [(j - y) % h for j in range(ch)]
        return _remap(img, xs, ys)
    # mirror: copies alternate between the picture and its mirror image
    def m(v, n):
        k, r = divmod(v, n)
        return r if k % 2 == 0 else n - 1 - r
    xs = [m(i - x, w) for i in range(cw)]
    ys = [m(j - y, h) for j in range(ch)]
    return _remap(img, xs, ys)


def _remap(img: Image.Image, xs, ys) -> Image.Image:
    src = img.tobytes()
    w = img.width
    rows = []
    for yy in ys:
        base = yy * w * 4
        row = bytearray(len(xs) * 4)
        for i, xx in enumerate(xs):
            o = base + xx * 4
            row[i * 4:i * 4 + 4] = src[o:o + 4]
        rows.append(bytes(row))
    return Image.frombytes("RGBA", (len(xs), len(ys)), b"".join(rows))


# ---- encoding ---------------------------------------------------------------------------

def png_bytes(img: Image.Image) -> bytes:
    bio = io.BytesIO()
    img.save(bio, format="PNG")
    return bio.getvalue()


class PixelMismatch(ValueError):
    """An exact-match recipe does not reproduce this Android reference."""


def _clean_transparent(img: Image.Image) -> Image.Image:
    """Fully transparent pixels -> (0, 0, 0, 0) so they share one palette slot."""
    r, g, b, a = img.convert("RGBA").split()
    mask = a.point(lambda v: 255 if v else 0)
    black = Image.new("RGBA", img.size, (0, 0, 0, 0))
    return Image.composite(img.convert("RGBA"), black, mask)


def colour_count(img: Image.Image, limit: int = 257) -> int:
    c = img.getcolors(limit)
    return len(c) if c is not None else limit


def encode(img: Image.Image, container: str, filter_flag: int, logical: Tuple[int, int]) -> Tuple[bytes, str, List[str]]:
    """(raw bytes, container actually used, notes)."""
    notes = []
    img = _clean_transparent(img)
    if container == "ICP":
        if colour_count(img) > 256:
            notes.append("more than 256 colours: written as INP instead of ICP")
            container = "INP"
        elif img.width & (img.width - 1) or img.height & (img.height - 1):
            notes.append(f"ICP physical size {img.size} is not a power of two (every retail ICP is)")
    if container == "ICP":
        from ..android_export.icp import encode_icp_dat
        return encode_icp_dat(img, filter_flag=filter_flag & 1, unknown1=int(logical[0]),
                              unknown2=int(logical[1])), "ICP", notes
    if container == "INP":
        return b"INP" + bytes([filter_flag & 1]) + png_bytes(img), "INP", notes
    if container == "PNG":
        return png_bytes(img), "PNG", notes
    raise ValueError(f"unknown container {container!r}")


def _resolve_encoding(opts: dict, meta: dict, stem: str) -> Tuple[str, int]:
    cont = opts.get("container", "auto")
    if cont in (None, "auto"):
        cont = meta.get("container") if meta.get("container") in ("ICP", "INP", "PNG") else \
            FAMILY_DEFAULTS.get(family_of(stem), ("PNG", 0))[0]
    filt = opts.get("filter", "auto")
    if filt in (None, "auto"):
        filt = int(meta.get("filter") or 0)
    return cont, int(filt)


def _logical(opts: dict, content: Tuple[int, int], canvas: Image.Image, meta: dict) -> Tuple[int, int]:
    lg = opts.get("logical", "content")
    if isinstance(lg, (list, tuple)):
        return int(lg[0]), int(lg[1])
    if lg == "canvas":
        return canvas.size
    if lg == "original" and meta.get("logical"):
        return tuple(meta["logical"])
    return content


# ---- the converters -------------------------------------------------------------------

def mobile_picture(item: PortItem, sources, opts: dict) -> Image.Image:
    s = item.source
    slot, pack, entry, pal = s["slot"], s.get("pack"), int(s["entry"]), int(s.get("palette", 0))
    if item.kind == "battle_bg":
        im = sources.battle_background(slot, entry, pal, int(opts.get("frame", 0)))
    elif item.kind == "monster":
        im = sources.image(slot, pack or "ene.dat", entry, pal)
    elif item.kind == "tileset":
        im = sources.tileset(slot, entry, pal)
    else:
        im = sources.image(slot, pack, entry, pal)
    if im is None:
        raise LookupError(f"{slot}: no picture for {pack or KINDS[item.kind][1]} entry {entry} palette {pal}")
    if item.kind == "monster" and s.get("palette_map"):
        from ..images.palette import replace_rgb
        im = replace_rgb(im, s["palette_map"])
    return im.convert("RGBA")


def convert_item(item: PortItem, sources, base: AndroidBase, ctx: Optional[dict] = None,
                 stem: Optional[str] = None, encode_files: bool = True, *, tile_trace=None) -> Converted:
    """Convert one port item (its target stem must be known: pass ``stem`` for add mode).

    ``encode_files=False`` skips the container encoding (previews)."""
    ctx = ctx or {}
    opts = effective_options(item)
    stem = stem or target_stem(item)
    if not stem:
        raise ValueError(f"{item.id}: no target stem")
    meta = base.meta(stem)
    companions = []
    if "field_repair" in item.source:
        from ..recreation.field_repairs import render_repair
        canvas, src = render_repair(item, sources, base, stem)
        logical = _logical(opts, canvas.size, canvas, meta)
        notes = ["Field correction with Android animation layout"]
    elif "field_effect" in item.source:
        from ..recreation.field_effects import render_effect
        canvas, src = render_effect(item, sources, base, stem)
        logical = _logical(opts, canvas.size, canvas, meta)
        notes = ["Mobile field effect with Android field animation layout"]
    elif item.source.get("derive") == "android":
        # G4 (recreation kit): Mobile-look art derived from the Android original, same canvas.
        from ..recreation.derive import derived_image
        canvas = derived_image(item, base, sources)
        src = canvas
        content = canvas.getbbox()
        logical = _logical(dict(opts, logical=opts.get("logical", "original")),
                           (content[2], content[3]) if content else canvas.size, canvas, meta)
        notes = ["derived from Android art (2:1 reduction, Mobile ramp)"]
    elif item.kind == "character":
        canvas, notes, src = _character(item, sources, base, opts, ctx, companions)
        content = canvas.getbbox()
        logical = _logical(dict(opts, logical=opts.get("logical", "original")),
                           (content[2], content[3]) if content else canvas.size, canvas, meta)
    elif item.kind == "tileset":
        if opts.get("tileset_layout"):
            from ..sprites.mobile_tile_to_android import make_source_provider
            from ..tilesets.recipes import render_recipe
            from ..tilesets.reconstruction import render_layout
            seed = None
            if opts.get("tileset_recipe"):
                seed, _, _ = _tileset(item, sources, base, dict(opts, fill_from_android=False), ctx, as_donor=True)
            provider = make_source_provider(sources.slots, ctx.get("sp_paths") or {})

            def bundled_recipe(key):
                return render_recipe(key, provider,
                                     lambda mc, var: base.original_image(f"mc{mc}_{var}"), as_donor=True)

            layout_stack = set()

            def render_bound_layout(path, target, *, seed=None, fill=False, trace=None):
                path = Path(path).resolve()
                if path in layout_stack:
                    raise ValueError(f"Tileset layout cycle at {path.name}")
                layout_stack.add(path)
                try:
                    return render_layout(path, sources, base.original_image(target), seed=seed, fill=fill,
                                         recipe_provider=bundled_recipe, native_provider=provider,
                                         layout_provider=layout_source, trace=trace)
                finally:
                    layout_stack.remove(path)

            def layout_source(path, target, *, seed_recipe=None):
                donor_seed = None
                if seed_recipe:
                    from ..tilesets.recipes import recipes
                    if target != "mc%d_%d" % tuple(recipes()[seed_recipe]["target"]):
                        raise ValueError("Donor layout seed belongs to a different Android target")
                    donor_seed = bundled_recipe(seed_recipe)
                return render_bound_layout(path, target, seed=donor_seed)[0]

            if tile_trace is not None:
                tile_trace.target = {"mc_id": item.target["id"], "variant": item.target.get("variant", 0)}
            canvas, notes, src = render_bound_layout(opts["tileset_layout"], stem, seed=seed,
                                                     fill=opts.get("fill_from_android", True), trace=tile_trace)
        else:
            canvas, notes, src = _tileset(item, sources, base, opts, ctx, trace=tile_trace)
        logical = _logical(opts, canvas.size, canvas, meta)
    else:
        src = mobile_picture(item, sources, opts)
        canvas, _pos, content = place(src, opts, meta.get("size"))
        logical = _logical(opts, content, canvas, meta)
        notes = []
        if opts.get("verify_pixels"):
            original = base.original_image(stem)
            if (original is None or original.size != canvas.size or
                    _clean_transparent(original).tobytes() != _clean_transparent(canvas).tobytes()):
                raise PixelMismatch(f"{stem} differs from the expected Mobile artwork. Retaining Android.")
    cont, filt = _resolve_encoding(opts, meta, stem)
    extra = [_companion(item, opts, base, stem + suffix, img, encode_files)
             for suffix, img in companions]
    if extra:
        notes.append("+ " + ", ".join(c.stem for c in extra))
    if not encode_files:
        if cont == "ICP" and colour_count(canvas) > 256:
            notes.append("more than 256 colours: will be written as INP")
        return Converted(item.id, item.kind, stem, canvas, tuple(logical), cont, filt, b"", b"", src, notes,
                         extra)
    raw, cont, enc_notes = encode(canvas, cont, filt, logical)
    return Converted(item.id, item.kind, stem, canvas, tuple(logical), cont, filt, raw,
                     png_bytes(_clean_transparent(canvas)), src, notes + enc_notes, extra)


def _companion(item: PortItem, opts: dict, base: AndroidBase, stem: str, canvas: Image.Image,
               encode_files: bool) -> Converted:
    """A second file one item writes (a battle sheet's ``_1`` menu sheet): the replaced file's
    container, filter and logical size."""
    meta = base.meta(stem)
    content = canvas.getbbox()
    logical = _logical({"logical": "original"}, (content[2], content[3]) if content else canvas.size,
                       canvas, meta)
    cont, filt = _resolve_encoding({"container": opts.get("container", "auto"),
                                    "filter": opts.get("filter", "auto")}, meta, stem)
    if not encode_files:
        return Converted(item.id, item.kind, stem, canvas, tuple(logical), cont, filt, b"", b"")
    raw, cont, notes = encode(canvas, cont, filt, logical)
    return Converted(item.id, item.kind, stem, canvas, tuple(logical), cont, filt, raw,
                     png_bytes(_clean_transparent(canvas)), None, notes)


def _character(item, sources, base, opts, ctx, companions=None):
    """chpk sheet -> fldchr layout through a mapping spec (ffd.sprites.mobile_to_android).

    A spec's ``companions`` (``[{"suffix": "_1", "spec": ...}]``, the job sheets' menu sheet)
    are converted too when the item's ``menu_sheet`` option is on; they land in
    ``companions`` as (suffix, image)."""
    import copy
    import os
    from ..sprites.mobile_to_android import load_mapping_spec, convert_mobile_sheet_to_android
    from ..animation.parser import parse_field_anm, parse_btl_anm
    s = item.source
    if s.get("compose"):
        # G3 (recreation kit): the same drawing, recoloured layer by layer.
        from ..recreation.compose import composed_image
        mob = composed_image(s, sources, base)
    else:
        mob = sources.image(s["slot"], "chpk.dat", int(s["entry"]), int(s.get("palette", 0)))
    if mob is None:
        raise LookupError(f"{s['slot']}: chpk entry {s['entry']} is empty")
    if opts.get("recolor") is not None:
        from .character_recolor import recolor_source
        mob = recolor_source(sources, s, opts["recolor"])
    spec_name = opts.get("spec", "auto")
    here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sprites", "mappings")
    if spec_name in (None, "auto"):
        size = mob.size
        if size == (112, 48):
            spec_name = "character_battle.json"
        elif size in ((80, 144), (80, 72), (64, 72), (48, 72)):
            spec_name = {2: "character_frog.json", 4: "character_mini.json"}.get(int(s["entry"]), "character_main.json")
        else:
            raise LookupError(f"no default mapping spec for a {size[0]}x{size[1]} chpk sheet; pick one")
    path = spec_name if os.path.isabs(spec_name) or os.path.exists(spec_name) else os.path.join(here, spec_name)
    spec = copy.deepcopy(load_mapping_spec(path))
    spec.setdefault("mobile_source", {}).update(chpk_entry=int(s["entry"]), palette=int(s.get("palette", 0)))
    at = spec.setdefault("android_target", {})
    if item.target.get("id") is not None:
        at["fldchr_id"] = int(item.target["id"])
    mode = at.get("mode", "field")
    anim = None
    if mode == "battle":
        data = base.file("btlanm_sp.dat")
        if data:
            for e in parse_btl_anm(data):
                if e.get("btl_entry") == at.get("btl_entry", 0) and e.get("btl_sub") == at.get("btl_sub", 0):
                    anim = e
                    break
    else:
        data = base.file("field_anm.dat")
        if data:
            ents = parse_field_anm(data)
            k = at.get("field_anm_entry", 1)
            anim = ents[k] if 0 <= k < len(ents) else None
    if anim is None:
        raise LookupError(f"the Android base has no {mode} animation entry for spec {os.path.basename(path)}")
    out = convert_mobile_sheet_to_android(mob, anim, spec, fill_missing=False)
    notes = [f"spec {os.path.basename(path)} ({mode})"]
    if opts.get("recolor") is not None:
        notes.append("experimental custom palette; source geometry preserved")
    if companions is not None and opts.get("menu_sheet", True):
        for comp in spec.get("companions") or []:
            cpath = os.path.join(os.path.dirname(path), comp["spec"])
            cspec = copy.deepcopy(load_mapping_spec(cpath))
            cat = cspec.get("android_target", {})
            canim = None
            for e in parse_btl_anm(base.file("btlanm_sp.dat") or b""):
                if e.get("btl_entry") == cat.get("btl_entry", 0) and e.get("btl_sub") == cat.get("btl_sub", 0):
                    canim = e
                    break
            if canim is None:
                notes.append(f"companion {comp['spec']}: no btlanm_sp entry")
                continue
            companions.append((comp.get("suffix", "_1"),
                               convert_mobile_sheet_to_android(mob, canim, cspec, fill_missing=False).convert("RGBA")))
    return out.convert("RGBA"), notes, mob


def _tileset(item, sources, base, opts, ctx, *, trace=None, as_donor=False):
    """Render the selected native palette/build using the shared sheet renderer."""
    from ..sprites.mobile_tile_to_android import (produce_build_tile, make_source_provider,
                                                 resolve_build_for_source)
    s, t = item.source, item.target
    slot, cid = s["slot"], int(s["entry"])
    pal = int(s.get("palette", 0))
    mc = int(t.get("id")) if t.get("id") is not None else cid
    var = int(t.get("variant", 0))
    builds = ctx.get("tileset_builds") if opts.get("use_build", True) else None
    resolver = sources.tile_resolver(slot)
    from ..tilesets.matching import source_chapter
    from ..tilesets.recipes import RecipeUnavailable, approved_recipes, recipes, render_recipe
    paths = ctx.get("sp_paths") or {}
    identity = source_chapter(paths, slot)
    chapter, build = resolve_build_for_source(resolver, cid, mc, var, builds, identity)
    fill = bool(opts.get("fill_from_android", True))
    provider = make_source_provider(sources.slots, paths)
    explicit = opts.get("tileset_recipe")
    replacing = t.get("mode", "replace") == "replace"
    recipe_key = explicit
    if not explicit and opts.get("use_build", True) and build is None:
        recipe_key = approved_recipes().get((mc, var))
    if recipe_key:
        recipe = recipes().get(recipe_key)
        matches = (recipe and recipe["target"] == [mc, var] and recipe["sources"][0] == [identity, cid, pal]
                   and replacing)
        if explicit and not matches:
            raise ValueError("The bundled tileset recipe requires its listed source and replacement target.")
        if matches:
            recipe_provider = provider
            source_image = sources.tileset(slot, cid, pal)
            if recipe.get("custom_source_sha256"):
                from ..maps.mc_overrides import get_custom_palette
                from ..sprites.mobile_tile_to_android import count_cpk_palettes
                count = count_cpk_palettes(sources.slots[slot], cid)
                custom = get_custom_palette(ctx.get("tileset_builds") or {}, slot, cid, pal - count)
                source_image = resolver.get_with_palette(cid, custom) if custom else None

                def recipe_provider(chapter, entry, palette):
                    if (chapter, entry, palette) == (identity, cid, pal):
                        return source_image
                    return provider(chapter, entry, palette)

            try:
                image = render_recipe(recipe_key, recipe_provider,
                                      lambda *target: base.original_image("mc%d_%d" % target), fill=fill,
                                      trace=trace, as_donor=as_donor)
            except RecipeUnavailable:
                if explicit:
                    raise
            else:
                notes = [f"Bundled tileset recipe: {recipe['label']}"]
                if not recipe["approved"]:
                    notes.append("Visually approved for the listed maps" if recipe.get("reviewed") else "Review candidate")
                scope = recipe.get("parameters", {}).get("map_scope", ())
                if scope:
                    notes.append("Verified map records: " + ", ".join(scope))
                if fill:
                    notes.append("Empty cells may be filled from the Android original")
                return image, notes, source_image
    img = produce_build_tile(
        resolver, cid, mc, var, builds,
        obb=base.proper if replacing else None, normalize=True, palette=pal,
        fill_from_android=fill, strategy=opts.get("palette_strategy", "native"),
        source_provider=provider,
        source_files=sources.slots[slot], chapter=slot, source_identity=identity, trace=trace,
        android_reference=base.original_image(f"mc{mc}_{var}") if replacing else None)
    if img is None:
        raise LookupError(f"{slot}: cpk {cid} palette {pal} not found")
    notes = ([f"saved tileset build ({chapter})"] if build is not None else
             [f"plain 2x of cpk {cid} palette {pal}"])
    if fill and (build is None or build.get("fill_from_android")):
        notes.append("empty 32 px cells may be filled from the Android original")
    return img.convert("RGBA"), notes, sources.tileset(slot, cid, pal)


def _fill_empty_cells(img: Image.Image, orig: Image.Image, cell: int) -> Image.Image:
    """Copy whole cells of ``orig`` into the fully transparent cells of ``img``."""
    out = img.copy()
    for y in range(0, img.height, cell):
        for x in range(0, img.width, cell):
            box = (x, y, x + cell, y + cell)
            if out.crop(box).getbbox() is None:
                out.paste(orig.crop(box).convert("RGBA"), (x, y))
    return out
