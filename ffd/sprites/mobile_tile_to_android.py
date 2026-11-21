"""Mobile cpk -> Android mc tileset-sheet converter.

Mirrors :mod:`mobile_to_android` (which handles character sprites) but
for *tilesets* (cpk*.dat / mc*.png). Tilesets are simpler than character
sheets:

* No ``field_anm.dat`` analog -- tiles are a uniform grid. The default
  conversion is just "2x nearest-neighbor upscale the Mobile sheet and
  paste it into an Android-sized canvas."
* No per-frame rectangles to resolve. Per-tile remapping is exposed as
  an optional ``cell_map`` for advanced cases where Android rearranges
  tiles relative to Mobile. Verified layout rules can also supply remaps.
* Fully transparent cells in the exact Android target stay transparent
  in the converted atlas, including when backfill is enabled.

Two wrinkles the converter handles
----------------------------------

1. **Missing tiles in Mobile source.** Some Mobile cpk sheets are
   smaller than their Android counterpart (e.g. Mobile 128x128 = 8x8
   tiles, Android 512x512 = 16x16 tiles). When ``fill_from_android``
   is on, every Android-cell-sized region in the converted output that
   is fully transparent gets back-filled from the original Android
   ``mc{id}_{variant}.png``. Result: a clean composite that uses
   Mobile pixels where they exist and Android pixels everywhere else.

2. **Color variants.** Android variants use names such as
   ``mc{id}_0.png`` and ``mc{id}_1.png``. The selected Mobile native
   palette normally supplies the colors. Two alternate strategies are:

   * ``palette_strategy='verbatim'`` (default): use the original
     ``Android/proper_obb/mc{id}_{variant}.png`` byte-for-byte. Simple
     and lossless but doesn't reflect Mobile-side edits.
   * ``palette_strategy='swap'``: extract a palette LUT by comparing
     ``mc{id}_0.png`` and ``mc{id}_{variant}.png`` (both paletted PNGs
     with the same indices, different RGB), then remap the converted
     Mobile base's colors accordingly. Lets a Mobile-sourced edit
     propagate across every variant.

Public API
----------

* :func:`convert_mobile_tileset_to_android` -- the main entry point
* :func:`apply_variant_palette_swap`        -- variant generator (a)
* :func:`make_tileset_starter_spec`         -- starter spec template
* :func:`lookup_mc_for_cpk`                 -- cpk_to_mc.json lookup
* :func:`load_android_mc_png`               -- decode mc*.png from OBB

Spec schema (``mode == 'tileset'``)
-----------------------------------

::

    {
      "name": "tileset_default",
      "mobile_source": {
        "chapter": null,
        "cpk_entry": 0,
        "palette": 0,
        "cell_w": 16, "cell_h": 16
      },
      "android_target": {
        "mode": "tileset",
        "mc_id": 0,
        "variant": 0,
        "output_size": [512, 512],
        "scale": 2,
        "cell_w": 32, "cell_h": 32,
        "fill_from_android": true,
        "palette_strategy": "verbatim"
      },
      "cell_map": {}
    }

``cell_map`` is an optional dict ``"{dst_col,dst_row}": {src_col,
src_row, flip_h}`` for advanced per-tile rearrangement. When empty
(the common case) the converter does the trivial 2x upscale.
"""

from __future__ import annotations

import io
import json
import os
from typing import Optional, Tuple

from PIL import Image


# ---------------------------------------------------------------------------
# Constants -- reviewed Mobile/Android cell sizes.
# ---------------------------------------------------------------------------

MOBILE_TILE_CELL = 16    # Mobile cpk tiles are 16x16 pixels each.
ANDROID_TILE_CELL = 32   # Android mc tiles are 32x32 pixels each.
DEFAULT_SCALE = 2        # Integer NN upscale Mobile -> Android pixel size.

# Most Android mc PNGs are 512x512 (16x16 grid of 32x32). A few sheets
# (mc34_0, mc60_0) are RGBA at 512x512. The converter defers to the
# ORIGINAL Android sheet's dimensions when ``android_orig_img`` is
# supplied (matching the original Android mc dimensions).
DEFAULT_OUTPUT_SIZE = (512, 512)


# ---------------------------------------------------------------------------
# Spec loader / starter template
# ---------------------------------------------------------------------------

def make_tileset_starter_spec(
    name: str,
    cpk_entry: int,
    mc_id: int,
    variant: int = 0,
    palette: int = 0,
    chapter: Optional[str] = None,
    output_size: Tuple[int, int] = DEFAULT_OUTPUT_SIZE,
    fill_from_android: bool = True,
    palette_strategy: str = "verbatim",
) -> dict:
    """Build a starter tileset mapping spec.

    Most fields take sensible defaults so callers only need to pass
    identity info (cpk_entry, mc_id, variant). ``palette_strategy``
    only matters for non-zero variants; for variant 0 it's ignored
    (Mobile cpk IS the source).
    """
    return {
        "name": name,
        "mobile_source": {
            "chapter": chapter,
            "cpk_entry": cpk_entry,
            "palette": palette,
            "cell_w": MOBILE_TILE_CELL,
            "cell_h": MOBILE_TILE_CELL,
        },
        "android_target": {
            "mode": "tileset",
            "mc_id": mc_id,
            "variant": variant,
            "output_size": list(output_size),
            "scale": DEFAULT_SCALE,
            "cell_w": ANDROID_TILE_CELL,
            "cell_h": ANDROID_TILE_CELL,
            "fill_from_android": fill_from_android,
            "palette_strategy": palette_strategy,
        },
        "cell_map": {},
    }


def load_tileset_mapping_spec(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_tileset_mapping_spec(spec: dict, path: str) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(spec, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# cpk -> mc auto-match using cpk_to_mc.json (with numeric fallback)
# ---------------------------------------------------------------------------

def lookup_mc_for_cpk(cpk_to_mc: dict, chapter: Optional[str],
                      cpk_entry: int, palette: Optional[int] = None,
                      overrides: Optional[dict] = None):
    """Resolve manual, per-palette, chapter, aggregate, then numeric matches.

    Compatibility tuple API; structured provenance lives in tilesets.matching.
    """
    if cpk_entry is None or cpk_entry < 0:
        return (None, 0, "numeric_fallback")
    from ..tilesets.matching import resolve_forward
    match = resolve_forward(cpk_to_mc, chapter, cpk_entry, palette, overrides)
    return match.mc_id, match.variant, match.method


def lookup_cpk_for_mc(cpk_to_mc: dict, mc_id: int, variant: int = 0,
                      overrides: Optional[dict] = None):
    """Compatibility reverse tuple; palette-aware consumers use binding records."""
    if mc_id is None or mc_id < 0:
        return (None, None, "numeric_fallback")
    from ..tilesets.matching import effective_bindings, reverse_candidates
    matches = reverse_candidates(effective_bindings(cpk_to_mc, overrides), mc_id, variant)
    if matches:
        match = matches[0]
        return match.chapter, match.entry, "exact" if match.variant == variant else "any_variant"
    return (None, mc_id, "numeric_fallback")


# ---------------------------------------------------------------------------
# Core converter: Mobile cpk image -> Android mc image
# ---------------------------------------------------------------------------

def _all_transparent(region: Image.Image) -> bool:
    """True when every pixel's alpha channel is 0."""
    if region.mode != "RGBA":
        region = region.convert("RGBA")
    extrema = region.getextrema()
    # extrema is ((rmin,rmax),(gmin,gmax),(bmin,bmax),(amin,amax))
    if not extrema or len(extrema) < 4:
        return False
    amin, amax = extrema[3]
    return amax == 0


def _fill_missing_cells_from_android(
    converted: Image.Image,
    android_orig: Image.Image,
    cell_w: int = ANDROID_TILE_CELL,
    cell_h: int = ANDROID_TILE_CELL,
    trace=None,
) -> Image.Image:
    """For every (cell_w x cell_h) tile-aligned region in ``converted``
    that is fully transparent, copy the corresponding region from
    ``android_orig``. Returns a NEW image; ``converted`` is not
    modified.
    """
    out = converted.convert("RGBA").copy()
    src = android_orig.convert("RGBA")
    w, h = out.size
    sw, sh = src.size
    n_filled = 0
    for y in range(0, h, cell_h):
        if y + cell_h > h:
            continue
        for x in range(0, w, cell_w):
            if x + cell_w > w:
                continue
            box = (x, y, x + cell_w, y + cell_h)
            region = out.crop(box)
            if not _all_transparent(region):
                continue
            # Sample matching region from Android orig (skip if OOB)
            if x + cell_w > sw or y + cell_h > sh:
                continue
            src_tile = src.crop(box)
            out.paste(src_tile, box)
            if trace is not None:
                trace.android((x // cell_w, y // cell_h), src, "Android backfill")
            n_filled += 1
    return out


def _apply_cell_map(
    base: Image.Image,
    mobile_native: Image.Image,
    cell_map: dict,
    src_cell_w: int,
    src_cell_h: int,
    dst_cell_w: int,
    dst_cell_h: int,
    scale: int,
    source_provider=None,
    trace=None,
) -> Image.Image:
    """Apply per-tile rearrangement on top of an already-upscaled base.

    ``cell_map`` keys are ``"col,row"`` (destination cell coords in the Android
    sheet).  Values are ``{"mobile_col", "mobile_row", "flip_h"}`` describing
    which Mobile cell to draw there.

    **Multi-source:** a value may additionally carry ``"src_cpk"`` (and optional
    ``"src_chapter"`` / ``"src_palette"``).  When present, that cell is taken
    from a DIFFERENT Mobile tileset -- resolved via
    ``source_provider(chapter, cpk, palette) -> native RGBA Image`` -- instead
    of the primary ``mobile_native``.  This lets one output mix tiles from
    several Mobile cpk sheets.  Cells with an unresolvable source fall back to
    the primary sheet; cells not in the map keep the identity 2x upscale.
    """
    if not cell_map:
        return base
    out = base.copy()
    prim_cols = mobile_native.size[0] // src_cell_w
    prim_rows = mobile_native.size[1] // src_cell_h
    for key, val in cell_map.items():
        try:
            dc_s, dr_s = key.split(",", 1)
            dc, dr = int(dc_s), int(dr_s)
            mc = int(val.get("mobile_col", -1))
            mr = int(val.get("mobile_row", -1))
        except (ValueError, AttributeError, TypeError):
            if trace is not None:
                trace.warn_key(key, "Invalid saved remap; renderer kept the underlying cell.")
            continue
        src_img, scols, srows = mobile_native, prim_cols, prim_rows
        source_info = dict(trace.source) if trace is not None else {}
        source_warning = None
        scpk = val.get("src_cpk")
        if scpk is not None and source_provider is not None:
            try:
                alt = source_provider(val.get("src_chapter"), scpk,
                                      val.get("src_palette", 0))
            except Exception:
                alt = None
            if alt is not None:
                src_img = alt
                scols = alt.size[0] // src_cell_w
                srows = alt.size[1] // src_cell_h
                source_info = {"chapter": val.get("src_chapter"), "cpk_entry": scpk,
                               "palette": val.get("src_palette", 0), "palette_kind": "native"}
                if trace is not None and hasattr(source_provider, "describe_source"):
                    source_info = source_provider.describe_source(val.get("src_chapter"), scpk,
                                                                   val.get("src_palette", 0))
            else:
                source_warning = "Secondary donor unavailable; renderer used the primary sheet."
        elif scpk is not None:
            source_warning = "No secondary-source provider; renderer used the primary sheet."
        if not (0 <= mc < scols and 0 <= mr < srows):
            if trace is not None:
                trace.warn_key(key, "Saved remap is outside the donor grid; renderer kept the underlying cell.")
                if source_warning:
                    trace.warn_key(key, source_warning)
            continue
        sx, sy = mc * src_cell_w, mr * src_cell_h
        cell = src_img.crop((sx, sy, sx + src_cell_w, sy + src_cell_h))
        if val.get("flip_h"):
            cell = cell.transpose(Image.FLIP_LEFT_RIGHT)
        scaled = cell.resize((src_cell_w * scale, src_cell_h * scale),
                             Image.NEAREST)
        out.paste(scaled, (dc * dst_cell_w, dr * dst_cell_h), scaled)
        if trace is not None:
            trace.remap((dc, dr), src_img, (mc, mr), source_info,
                        flip=val.get("flip_h"), warning=source_warning)
    return out


def make_source_provider(sp_slots, sp_paths=None):
    """Build a ``provider(chapter, cpk, palette) -> native RGBA Image`` over a
    project's ``sp_slots`` (chapter -> {filename: bytes}), for resolving
    multi-source ``cell_map`` cells.  Resolvers + rendered images are cached;
    returns ``None`` for an unknown chapter/cpk.  ``sp_slots`` may be empty."""
    sp_slots = dict(sp_slots or {})
    from ..tilesets.matching import source_chapter
    for slot, files in list(sp_slots.items()):
        sp_slots.setdefault(source_chapter(sp_paths, slot), files)
    _res, _cache = {}, {}

    def _find_files(chapter):
        if chapter in sp_slots:
            return sp_slots[chapter]
        dense = str(chapter).replace(" ", "")
        for k, v in sp_slots.items():
            if str(k).replace(" ", "") == dense:
                return v
        return None

    def _resolver(chapter):
        files = _find_files(chapter)
        if files is None:
            return None
        from ..tilesets.parser import MobileTilesetResolver
        rid = id(files)
        if rid not in _res:
            _res[rid] = MobileTilesetResolver(files)
        return _res[rid]

    def provider(chapter, cpk, palette=0):
        try:
            cpk = int(cpk); palette = int(palette or 0)
        except (TypeError, ValueError):
            return None
        key = (str(chapter), cpk, palette)
        if key in _cache:
            return _cache[key]
        resolver = _resolver(chapter)
        image = resolver.get(cpk, palette) if resolver is not None else None
        img = image.convert("RGBA") if image is not None else None
        _cache[key] = img
        return img

    def with_palette(chapter, cpk, colors):
        resolver = _resolver(chapter)
        return resolver.get_with_palette(cpk, colors) if resolver is not None else None

    def describe_source(chapter, cpk, palette=0):
        files = _find_files(chapter)
        requested = int(palette or 0)
        count = count_cpk_palettes(files, int(cpk)) if files else 0
        actual = requested if 0 <= requested < count else 0
        slot = next((k for k, v in sp_slots.items() if v is files and k in (sp_paths or {})), chapter)
        return {"chapter": source_chapter(sp_paths, slot), "slot": slot,
                "cpk_entry": int(cpk), "palette": actual, "requested_palette": requested,
                "palette_kind": "native", "palette_fallback": actual != requested}
    provider.describe_source = describe_source
    provider.with_palette = with_palette
    return provider


def preserve_android_empty_cells(output, reference, *, cell_w=ANDROID_TILE_CELL,
                                  cell_h=ANDROID_TILE_CELL, trace=None):
    """Clear output cells whose corresponding Android layout cell has no alpha."""
    if reference is None:
        return output
    alpha = reference.convert("RGBA").getchannel("A")
    width = min(output.width, reference.width)
    height = min(output.height, reference.height)
    for y in range(0, height - cell_h + 1, cell_h):
        for x in range(0, width - cell_w + 1, cell_w):
            box = (x, y, x + cell_w, y + cell_h)
            if alpha.crop(box).getbbox() is None:
                output.paste((0, 0, 0, 0), box)
                if trace is not None:
                    trace.recipe_cell((x // cell_w, y // cell_h), "Transparent Android layout cell", [])
    return output


_SAME_AS_FILL_REFERENCE = object()


def convert_mobile_tileset_to_android(
    mobile_img: Image.Image,
    spec: Optional[dict] = None,
    android_orig_img: Optional[Image.Image] = None,
    source_provider=None,
    trace=None,
    *,
    android_layout_img=_SAME_AS_FILL_REFERENCE,
    variant_recolor=None,
) -> Image.Image:
    """Convert a Mobile cpk tileset PNG into an Android mc PNG layout.

    Args:
      mobile_img: PIL image of the Mobile cpk tileset (any size that's
        a multiple of ``mobile_source.cell_w/cell_h``).
      spec: tileset mapping spec dict (see module docstring). If None,
        a default spec with identity 2x upscale is used.
      android_orig_img: original Android ``mc{id}_{variant}.png`` (used
        for ``fill_from_android`` and to infer ``output_size`` when the
        spec doesn't pin it). Optional.

    Returns:
      A new PIL Image in RGBA mode at ``output_size`` (defaults to
      ``android_orig_img.size`` when present, else 512x512).
    """
    spec = spec or {}
    ms = spec.get("mobile_source", {})
    at = spec.get("android_target", {})
    scale = int(at.get("scale", DEFAULT_SCALE) or DEFAULT_SCALE)
    src_cell_w = int(ms.get("cell_w", MOBILE_TILE_CELL) or MOBILE_TILE_CELL)
    src_cell_h = int(ms.get("cell_h", MOBILE_TILE_CELL) or MOBILE_TILE_CELL)
    dst_cell_w = int(at.get("cell_w", ANDROID_TILE_CELL) or ANDROID_TILE_CELL)
    dst_cell_h = int(at.get("cell_h", ANDROID_TILE_CELL) or ANDROID_TILE_CELL)
    fill_from_android = bool(at.get("fill_from_android", True))
    layout = android_orig_img if android_layout_img is _SAME_AS_FILL_REFERENCE else android_layout_img

    # Default to Android original sheet's dims when no explicit size in spec.
    if "output_size" in at and at["output_size"]:
        ow, oh = at["output_size"]
    elif android_orig_img is not None:
        ow, oh = android_orig_img.size
    else:
        ow, oh = DEFAULT_OUTPUT_SIZE

    # Step 1: 2x NN upscale entire Mobile sheet. Always integer NN
    # (feedback-pixel-art-scaling).
    src = mobile_img.convert("RGBA")
    mw, mh = src.size
    if trace is not None:
        trace.begin(src, spec)
    upscaled = src.resize((mw * scale, mh * scale), Image.NEAREST)

    # Step 2: paste upscaled Mobile into an Android-size canvas
    # (pasted at 0,0 -- Android sheets are Mobile-aligned in the
    # observed cases).
    out = Image.new("RGBA", (ow, oh), (0, 0, 0, 0))
    out.paste(upscaled, (0, 0), upscaled)

    # Apply verified stock geometry, then any saved per-cell rearrangement.
    from ..tilesets.geometry import copy_verified_mobile_cells, retain_verified_android_cells, verified_geometry
    cell_map = spec.get("cell_map") or {}
    geometry = None
    if (src_cell_w, src_cell_h, dst_cell_w, dst_cell_h, scale, out.size) == (16, 16, 32, 32, 2, (512, 512)):
        geometry = verified_geometry(src, layout, at.get("mc_id"), at.get("variant", 0))
    if geometry:
        copy_verified_mobile_cells(out, src, geometry, overrides=cell_map, trace=trace)
    if cell_map:
        out = _apply_cell_map(out, src, cell_map,
                              src_cell_w, src_cell_h,
                              dst_cell_w, dst_cell_h, scale,
                              source_provider=source_provider, trace=trace)

    # Recolour only the Mobile composition, before any Android material is copied.
    adaptation = at.get("palette_adaptation") or {}
    adaptation_label = "native"
    if adaptation.get("mode") == "nearest_android":
        strength = max(0, min(100, int(adaptation.get("strength", 100))))
        if android_orig_img is not None and strength:
            adapted = apply_nearest_variant(out, android_orig_img)
            out = Image.blend(out, adapted, strength / 100)
            adaptation_label = f"nearest Android colors ({strength}%, Mobile pixels only)"
        elif android_orig_img is None and trace is not None:
            trace.context["adaptation_warning"] = "Palette adaptation unavailable: Android reference missing."

    # Step 3.5 (optional): force-Android cells. For each "col,row" in
    # ``android_target.force_android_cells``, paste the Android original
    # tile at that position. Runs AFTER cell_map (so a force-Android
    # entry overrides a Mobile remap for the same cell) and BEFORE the
    # transparent-tile backfill (so explicit force takes priority over
    # the heuristic fill).
    force_cells = at.get("force_android_cells") or []
    if trace is not None and force_cells and android_orig_img is None:
        for key in force_cells:
            trace.warn_key(key, "Forced Android tile unavailable; the Android original could not be loaded.")
    if force_cells and android_orig_img is not None:
        out = _apply_force_android_cells(
            out, android_orig_img, force_cells,
            cell_w=dst_cell_w, cell_h=dst_cell_h, trace=trace)

    # Step 4 (optional): backfill transparent tiles from the Android
    # original sheet.
    if fill_from_android and android_orig_img is not None:
        out = _fill_missing_cells_from_android(out, android_orig_img,
                                               cell_w=dst_cell_w,
                                               cell_h=dst_cell_h, trace=trace)

    if variant_recolor is not None:
        out = variant_recolor(out)
    if geometry:
        retain_verified_android_cells(out, layout, geometry, trace)
    preserve_android_empty_cells(out, layout, cell_w=dst_cell_w, cell_h=dst_cell_h, trace=trace)
    return trace.finish(out, adaptation_label) if trace is not None else out


def render_tileset_variant(mobile_img, android_fill_img, android_variant_img,
                           *, mc_id, variant, fill, strategy, obb, spec=None,
                           source_provider=None, custom_palette=False, trace=None):
    """Single source of truth for converting one Mobile cpk tileset into one
    Android ``mc{id}_{variant}`` image.

    This is the EXACT logic the SpriteConverter preview pane uses
    (``converter_tab._render_tileset_preview``), factored out so the live
    preview and the Android-Export mass-convert produce identical pixels.

    Args:
      mobile_img:          rendered Mobile cpk (RGBA) at the chosen palette
                           (preview: ``self._mobile_img``).
      android_fill_img:    Android original consulted for ``fill_from_android``
                           (preview: ``self._tileset_android_orig_img``).
      android_variant_img: the Android ``mc{id}_{variant}`` image, used for
                           ``output_size`` and the verbatim pass-through
                           (preview: ``self._android_img``).
      mc_id, variant:      target tileset identity.
      fill:                fill-missing-cells-from-Android toggle.
      strategy:            ``"native"``, ``"verbatim"``, ``"swap"`` or ``"nearest"``.
      obb:                 loaded OBB files dict (palette-swap source).
      spec:                optional working spec (carries cell_map /
                           force_android / mobile_source.palette); a starter
                           spec is synthesised when ``None``.
      custom_palette:      preserve authored colors, bypassing automatic variant
                           copying and recoloring. The input spec is never mutated.

    Variant 0 always converts from Mobile.  variant>0 + ``verbatim`` returns the
    Android variant unchanged.  variant>0 + ``swap`` converts the Mobile base
    then applies the palette LUT.  Returns an RGBA Image, or ``None``.
    """
    if mobile_img is None:
        return None
    variant = int(variant or 0)
    if android_variant_img is None and mc_id is not None:
        android_variant_img = load_android_mc_png(obb, mc_id, variant)
    from copy import deepcopy
    spec = deepcopy(spec) if spec else make_tileset_starter_spec(
        "export", cpk_entry=0, mc_id=mc_id or 0, variant=variant)
    at = spec.setdefault("android_target", {})
    at["mc_id"] = mc_id
    at["variant"] = variant
    at["fill_from_android"] = bool(fill)
    at["palette_strategy"] = strategy
    if android_variant_img is not None:
        at["output_size"] = list(android_variant_img.size)
    explicit_adaptation = at.get("palette_adaptation", {}).get("mode") == "nearest_android"
    if explicit_adaptation:
        # Saved per-build adaptation supersedes the old whole-sheet strategy.
        strategy = "native"
    if not custom_palette and variant > 0 and strategy == "verbatim":
        image = android_variant_img.convert("RGBA") if android_variant_img is not None else None
        return trace.verbatim(image, mc_id, variant) if trace is not None and image is not None else image
    variant_recolor = None
    if not custom_palette and variant > 0 and strategy == "swap":
        base_pal_img = load_android_mc_png(obb, mc_id, 0, preserve_palette=True)
        target_pal_img = load_android_mc_png(
            obb, mc_id, variant, preserve_palette=True)
        if base_pal_img is not None and target_pal_img is not None:
            variant_recolor = lambda image: apply_variant_palette_swap(image, base_pal_img, target_pal_img)
    if not custom_palette and strategy == "nearest":
        # Applies to ANY variant (incl 0): snap the converted Mobile base to the
        # nearest colour in this variant's Android palette -- recolours variant>0
        # AND cleans the washed Mobile palette on variant 0.
        av = (android_variant_img if android_variant_img is not None
              else load_android_mc_png(obb, mc_id, variant))
        if av is not None:
            variant_recolor = lambda image: apply_nearest_variant(image, av)
    result = convert_mobile_tileset_to_android(
        mobile_img, spec, android_fill_img, source_provider=source_provider, trace=trace,
        android_layout_img=android_variant_img, variant_recolor=variant_recolor)
    return trace.finish(result, strategy) if trace is not None and variant_recolor is not None else result


def _apply_force_android_cells(base: Image.Image,
                                android_orig: Image.Image,
                                force_cells,
                                cell_w: int = ANDROID_TILE_CELL,
                                cell_h: int = ANDROID_TILE_CELL,
                                trace=None
                                ) -> Image.Image:
    """For every ``"col,row"`` string in ``force_cells``, paste the
    corresponding ``(cell_w x cell_h)`` tile from ``android_orig`` into
    ``base``. Out-of-range coords are silently skipped (so a stale
    override from a different-sized sheet doesn't crash).
    """
    out = base.convert("RGBA").copy()
    src = android_orig.convert("RGBA")
    w, h = out.size
    sw, sh = src.size
    for key in force_cells:
        try:
            c_s, r_s = key.split(",", 1)
            c = int(c_s); r = int(r_s)
        except (ValueError, AttributeError):
            continue
        x = c * cell_w
        y = r * cell_h
        if (x < 0 or y < 0 or x + cell_w > w or y + cell_h > h
                or x + cell_w > sw or y + cell_h > sh):
            continue
        tile = src.crop((x, y, x + cell_w, y + cell_h))
        out.paste(tile, (x, y))
        if trace is not None:
            trace.android((c, r), src, "Forced Android cell")
    return out


# ---------------------------------------------------------------------------
# Palette-swap variant generator (strategy 'swap')
# ---------------------------------------------------------------------------

def _paletted_to_palette_rgb(img: Image.Image):
    """Return a list of 256 (R,G,B) tuples for a paletted image, or
    None if the image isn't in P mode."""
    if img.mode != "P":
        return None
    pal = img.getpalette()
    if not pal:
        return None
    # Pad/truncate to 256 entries
    pal = pal[: 256 * 3] + [0] * max(0, 256 * 3 - len(pal))
    return [tuple(pal[i*3:i*3+3]) for i in range(256)]


def apply_variant_palette_swap(
    converted_base: Image.Image,
    android_base_variant_img: Image.Image,
    android_target_variant_img: Image.Image,
) -> Image.Image:
    """Generate a non-zero variant of a converted Mobile-sourced tile
    sheet by re-mapping its colors.

    Both ``android_base_variant_img`` (the Android variant 0 PNG) and
    ``android_target_variant_img`` (e.g. variant 1 PNG) should be in
    paletted mode (mc*.png are all 'P' mode 256-color). Their palette
    indices align 1:1 (same tile shapes), so the (base_rgb -> target_rgb)
    delta IS the palette swap LUT.

    For each pixel in ``converted_base`` (RGBA), we look up its RGB
    in the LUT; on hit we replace, on miss we keep the original pixel
    (so Mobile-sourced colors that don't exist in the Android palette
    survive unchanged).

    Returns a new RGBA image of the same size as ``converted_base``.
    """
    base_pal = _paletted_to_palette_rgb(android_base_variant_img)
    target_pal = _paletted_to_palette_rgb(android_target_variant_img)
    if base_pal is None or target_pal is None:
        # Non-paletted variant -- can't do a palette swap. Return base
        # unchanged so caller can decide what to do.
        return converted_base.convert("RGBA").copy()

    # Build LUT: base_rgb -> target_rgb. Index 0 in palette PNGs is
    # typically the transparent / sentinel color; we skip duplicates so
    # multiple indices with the same base color resolve to the FIRST
    # target color (whichever index won the dict slot first).
    lut = {}
    for i, base_rgb in enumerate(base_pal):
        if base_rgb in lut:
            continue
        lut[base_rgb] = target_pal[i]

    # Apply pixel-wise. PIL doesn't have a built-in fast LUT for RGBA
    # so we walk pixels via getdata/putdata -- acceptable for 512x512.
    src = converted_base.convert("RGBA")
    pixels = list(src.getdata())
    out_pixels = []
    for r, g, b, a in pixels:
        rgb = (r, g, b)
        if rgb in lut:
            nr, ng, nb = lut[rgb]
            out_pixels.append((nr, ng, nb, a))
        else:
            out_pixels.append((r, g, b, a))
    out = Image.new("RGBA", src.size)
    out.putdata(out_pixels)
    return out


def apply_nearest_variant(base_out, target_variant_img):
    """Recolour a converted Mobile base to the TARGET variant's palette by
    NEAREST-colour matching.

    Unlike :func:`apply_variant_palette_swap` (exact-RGB -> index -> variant-RGB,
    which mis-maps when the variant palettes are not index-aligned and so paints
    e.g. grey marble orange), every opaque pixel here is mapped to the closest
    colour actually present in ``target_variant_img``.  No misses, no index
    collisions -- the result is colour-consistent with the real Android variant.
    Uses only the variant's opaque colours (so the transparent sentinel never
    leaks in), and matches per-unique-colour for speed.  Returns an RGBA Image.
    """
    import numpy as np
    base = base_out.convert("RGBA")
    a = np.array(base)
    ta = np.array(target_variant_img.convert("RGBA"))
    pal = np.unique(ta[ta[..., 3] > 16][:, :3], axis=0).astype(np.int32)
    op = a[..., 3] > 16
    if len(pal) == 0 or not op.any():
        return base
    px = a[op][:, :3].astype(np.int32)
    uniq, inv = np.unique(px, axis=0, return_inverse=True)
    # (U,1,3) - (1,P,3) -> (U,P) squared distance; U,P both small (<~300, <~256)
    d = ((uniq[:, None, :] - pal[None, :, :]) ** 2).sum(axis=2)
    nearest = pal[d.argmin(axis=1)]
    out = a.copy()
    # NumPy 2.0 may retain a trailing dimension on unique's inverse indices.
    out[op, :3] = nearest[inv.reshape(-1)].astype(a.dtype)
    return Image.fromarray(out, "RGBA")


# ---------------------------------------------------------------------------
# Android mc PNG helpers
# ---------------------------------------------------------------------------


def load_android_mc_png(obb_files: dict, mc_id: int,
                        variant: int = 0,
                        preserve_palette: bool = False
                        ) -> Optional[Image.Image]:
    """Load an Android tileset from decoded PNG or its raw OBB container.

    Args:
      obb_files: dict of filename -> bytes (FFData.obb_files).
      mc_id, variant: target tileset identity.
      preserve_palette: when True, keep paletted P mode so the palette
        is accessible (used by the palette-swap path). When False
        (default), convert to RGBA for compositing.

    Returns:
      A PIL Image, or None if the file isn't present.
    """
    if not obb_files:
        return None
    name = f"mc{mc_id}_{variant}.png"
    blob = obb_files.get(name)
    if blob is None:
        raw = obb_files.get(f"mc{mc_id}_{variant}.dat")
        if raw is None:
            return None
        from ..ports.android import decode_container
        try:
            return decode_container(raw)
        except (OSError, ValueError, AttributeError):
            return None
    try:
        img = Image.open(io.BytesIO(blob))
        if preserve_palette and img.mode == "P":
            return img.copy()
        return img.convert("RGBA")
    except Exception:
        return None


def list_android_mc_variants(obb_files: dict, mc_id: int) -> list:
    """Return sorted list of variant ints available for a given mc_id.
    Empty list when the OBB has no ``mc{mc_id}_*.png`` entries.
    """
    if not obb_files:
        return []
    prefix = f"mc{mc_id}_"
    variants = set()
    for name in obb_files:
        if not (name.startswith(prefix) and name.endswith((".png", ".dat"))):
            continue
        tail = name[len(prefix):-4]
        try:
            variants.add(int(tail))
        except ValueError:
            continue
    return sorted(variants)


def list_android_mc_ids(obb_files: dict) -> list:
    """Return sorted list of mc_id ints present in the OBB."""
    if not obb_files:
        return []
    ids = set()
    for name in obb_files:
        if not (name.startswith("mc") and name.endswith(".png")):
            continue
        body = name[2:-4]
        head = ""
        for ch in body:
            if ch.isdigit():
                head += ch
            else:
                break
        if head and "_" in body[len(head):]:
            try:
                ids.add(int(head))
            except ValueError:
                continue
    return sorted(ids)


# ---------------------------------------------------------------------------
# Mobile cpk palette enumeration
# ---------------------------------------------------------------------------

def count_cpk_palettes(sp_files: dict, entry_id: int) -> int:
    """Return how many palette variants the Mobile cpk entry has.

    The cpk chunk format stores N sub-records starting with N 4-byte
    offsets at byte 0; the first sub-record is the ic image (containing
    the default palette), and entries 1..N-1 are alternate palettes.
    So the count equals ``first4 // 4``.

    Returns 1 if anything fails to parse (the default palette is
    always available since it's embedded in the ic record).
    """
    if not sp_files or entry_id is None:
        return 1
    try:
        from ..tilesets.parser import (
            parse_cpk_index_mobile, flat_pack_index,
        )
        boot = sp_files.get("boot_data.dat")
        if not boot:
            return 1
        idx = flat_pack_index(parse_cpk_index_mobile(boot))
        if entry_id not in idx:
            return 1
        pack_n, off, sz = idx[entry_id]
        cpk_name = f"cpk{pack_n}.dat"
        chunk_blob = sp_files.get(cpk_name)
        if not chunk_blob:
            return 1
        chunk = chunk_blob[off:off + sz]
        if len(chunk) < 4:
            return 1
        import struct
        first4 = struct.unpack(">I", chunk[:4])[0]
        if first4 == 0 or first4 % 4 != 0 or first4 > len(chunk):
            return 1
        n = first4 // 4
        return max(1, int(n))
    except Exception:
        return 1


# ---------------------------------------------------------------------------
# Build-aware tile production (shared by Maps preview + map/tileset exports)
# ---------------------------------------------------------------------------

def _spec_for_build(build, output_size=(512, 512)):
    """Translate a stored build record into a convert_mobile_tileset_to_android
    spec dict. ``build`` may be None (plain identity 2x upscale)."""
    at = {
        "mode": "tileset",
        "output_size": [int(output_size[0]), int(output_size[1])],
        "scale": DEFAULT_SCALE,
        "cell_w": ANDROID_TILE_CELL, "cell_h": ANDROID_TILE_CELL,
        "fill_from_android": bool(build.get("fill_from_android")) if build else False,
    }
    if build and build.get("force_android_cells"):
        at["force_android_cells"] = list(build["force_android_cells"])
    if build and build.get("palette_adaptation"):
        at["palette_adaptation"] = dict(build["palette_adaptation"])
    spec = {
        "name": "build",
        "mobile_source": {"cell_w": MOBILE_TILE_CELL, "cell_h": MOBILE_TILE_CELL},
        "android_target": at,
        "cell_map": dict(build.get("cell_map") or {}) if build else {},
    }
    return spec


def resolve_build_for_source(resolver, cpk_id, mc_id, variant, builds_data, source_identity=None):
    """Reject a different destination or an incompatible indexed palette."""
    from ..maps.mc_overrides import resolve_tileset_build
    count, _palette = resolver.get_palette(cpk_id, 0)
    return resolve_tileset_build(builds_data or {}, cpk_id, variant,
                                 mc_id=mc_id, palette_size=count or None,
                                 source_identity=source_identity)


def produce_build_tile(resolver, cpk_id, mc_id, variant, builds_data,
                       obb=None, normalize=False, output_size=(512, 512),
                       source_provider=None, palette=0, fill_from_android=None,
                       strategy="native", source_files=None, chapter=None, trace=None, source_identity=None,
                       android_reference=None):
    """Render a selected native palette or saved build through the shared renderer.

    Legacy inheritance and authored inline palettes are retained; explicit
    sharing policies use the loaded source identity. Destination variant is
    never used as a native palette index.
    Explicit conversion failures propagate instead of returning a 16px sheet as
    a successful Android result. A missing source image still returns None.
    """
    _chapter, build = resolve_build_for_source(resolver, cpk_id, mc_id, variant, builds_data,
                                              source_identity=source_identity or chapter)
    inline_palette = build.get("palette") if build else None
    if inline_palette is None and source_files is not None:
        count = count_cpk_palettes(source_files, cpk_id)
        if palette >= count:
            from ..maps.mc_overrides import get_custom_palette
            inline_palette = get_custom_palette(builds_data or {}, chapter, cpk_id, palette - count)
            if inline_palette is None:
                return None
    base = (resolver.get_with_palette(cpk_id, inline_palette) if inline_palette
            else resolver.get(cpk_id, palette))
    if base is None:
        return None
    if build is None and not normalize and fill_from_android is None and strategy == "native":
        return base
    spec = _spec_for_build(build, output_size)
    spec["mobile_source"].update(chapter=source_identity or chapter, slot=chapter, cpk_entry=cpk_id, palette=palette,
        palette_kind="saved build" if build and inline_palette else "custom" if inline_palette else "native")
    spec["android_target"].update(mc_id=mc_id, variant=variant)
    if trace is not None:
        from copy import deepcopy
        trace.context.update(build_chapter=_chapter, build_note=build.get("note") if build else None,
                             build_sharing=deepcopy(build.get("sharing", {"mode": "legacy"})) if build else None,
                             fill_variant=variant)
    fill = bool(build.get("fill_from_android")) if build else False
    if fill_from_android is not None:
        fill = bool(fill_from_android) and (fill if build else True)
    original = android_reference if android_reference is not None else load_android_mc_png(obb or {}, mc_id, variant)
    fill_image = original
    if fill_image is None and (fill or (build and build.get("force_android_cells"))):
        fill_image = load_android_mc_png(obb or {}, mc_id, 0)
        if trace is not None and fill_image is not None:
            trace.context["fill_variant"] = 0
    return render_tileset_variant(
        base, fill_image, original, mc_id=mc_id, variant=variant,
        fill=fill, strategy="native" if build is not None else strategy,
        obb=obb or {}, spec=spec, source_provider=source_provider,
        custom_palette=bool(inline_palette), trace=trace)
