"""One Mobile sheet provider for Maps, extracted maps and batch tileset export."""
from __future__ import annotations

from .matching import (TilesetBinding, chapter_key, effective_bindings,
                       reverse_candidates, source_chapter, loaded_mapping_tables)
from .parser import MobileTilesetResolver
from .provenance import TileProvenance
from .recipes import RecipeUnavailable, approved_recipes, recipes, render_recipe
from ..sprites.mobile_tile_to_android import (
    load_android_mc_png, make_source_provider, produce_build_tile,
    list_android_mc_variants, resolve_build_for_source,
)


def mobile_tileset_provider(data, *, fill_from_android=None, strategy="native", with_provenance=False,
                            use_bundled=True):
    """Return cached ``get(mc, variant)`` plus selected binding provenance.

    Available sources are filtered before ranking; an unloaded best candidate
    cannot hide a loaded alternative. The final numeric fallback remains tagged
    unverified. Untouched builds retain legacy inheritance; scoped builds use
    the actual loaded source identity. Use ``use_bundled=False`` when comparing
    the original pre-reconstruction conversion.
    """
    slots = data.sp_slots or {}
    paths = getattr(data, "sp_paths", {}) or {}
    resolvers, aliases = {}, {}
    for slot, files in slots.items():
        if not files:
            continue
        resolvers[slot] = MobileTilesetResolver(files)
        for label in (slot, source_chapter(paths, slot)):
            aliases[chapter_key(label).casefold()] = slot

    def slot_for(chapter):
        return aliases.get(chapter_key(chapter).casefold())

    table, overrides = loaded_mapping_tables(data.cpk_to_mc(), data.cpk_to_mc_overrides(), slots, paths)
    bindings = [b for b in effective_bindings(table, overrides)
                if slot_for(b.chapter) is not None]
    from copy import deepcopy
    builds = deepcopy(data.custom_palettes())
    obb = data.obb_files or {}
    provider = make_source_provider(slots, paths)
    images, selected, fallbacks, provenance = {}, {}, [], {}
    bundled = {target: name for target, name in approved_recipes().items()
               if all(slot_for(source[0]) is not None for source in recipes()[name]["sources"])
               and "mc%d_%d.png" % target in obb} if use_bundled else {}

    def has_saved_build(binding):
        slot = slot_for(binding.chapter)
        _, build = resolve_build_for_source(resolvers[slot], binding.entry, binding.mc_id,
                                            binding.variant, builds, source_chapter(paths, slot))
        return build is not None

    def get(mc_id, variant=0):
        key = (mc_id, variant)
        if key in images:
            return images[key]
        candidates = reverse_candidates(bindings + fallbacks, mc_id, variant)
        # Numeric identity is a legacy preview fallback, never matching evidence.
        for slot in resolvers:
            # Numeric fallback must not resurrect a source manually moved away.
            controlled = [b for b in bindings if b.entry == mc_id and b.manual
                          and b.palette in (None, 0) and slot_for(b.chapter) == slot]
            if controlled and all(b.mc_id != mc_id for b in controlled):
                continue
            candidates.append(TilesetBinding(slot, mc_id, 0, mc_id, variant, "numeric_fallback"))
        if key in bundled and (variant == 0 or strategy == "native"):
            name = bundled[key]
            chapter, entry, palette = recipes()[name]["sources"][0]
            recipe_binding = TilesetBinding(chapter, entry, palette, mc_id, variant, "bundled_recipe")
            # Project-authored builds retain priority over bundled defaults.
            if has_saved_build(recipe_binding):
                candidates.insert(0, recipe_binding)
            elif not any(has_saved_build(binding) for binding in candidates):
                trace = TileProvenance() if with_provenance else None
                try:
                    images[key] = render_recipe(name, provider, lambda *target: load_android_mc_png(obb, *target),
                                                fill=bool(fill_from_android), trace=trace)
                except RecipeUnavailable:
                    pass
                else:
                    selected[key] = recipe_binding
                    if trace is not None:
                        provenance[key] = trace
                    return images[key]
        for binding in candidates:
            slot = slot_for(binding.chapter)
            resolver = resolvers[slot]
            trace = TileProvenance() if with_provenance else None
            image = produce_build_tile(
                resolver, binding.entry, mc_id, variant, builds, obb=obb,
                normalize=True, source_provider=provider,
                palette=binding.palette if binding.palette is not None else 0,
                fill_from_android=fill_from_android, strategy=strategy,
                source_files=slots[slot], chapter=slot, trace=trace,
                source_identity=source_chapter(paths, slot))
            if image is None:
                continue
            images[key] = image
            selected[key] = binding
            if trace is not None:
                trace.context.update(binding_method=binding.method, binding_chapter=binding.chapter,
                    binding_variant=binding.variant, requested_variant=variant, sad=binding.sad,
                    evidence_chapter=binding.evidence_chapter)
                provenance[key] = trace
            return image
        images[key] = None
        return None

    get.resolutions = selected
    get.bindings = bindings
    get.provenance = provenance
    # Include legacy numeric fallbacks in batch base targets, as before.
    base_targets, base_bindings = set(), []
    from .matching import resolve_forward
    for slot, resolver in resolvers.items():
        chapter = source_chapter(paths, slot)
        for entry in resolver.cpk_index:
            binding = resolve_forward(table, chapter, entry, 0, overrides)
            base_targets.add((binding.mc_id, binding.variant))
            base_bindings.append(binding)
            if binding.method == "aggregate":
                fallbacks.append(binding)
    get.base_targets = base_targets | bundled.keys()
    get.base_bindings = base_bindings
    return get


def export_targets(provider, obb, builds, include_variants):
    """Plan target identities once, so duplicate sources cannot overwrite output."""
    targets = set(provider.base_targets)
    if include_variants:
        targets.update((b.mc_id, b.variant) for b in provider.bindings)
        for mc in {m for m, _v in targets}:
            targets.update((mc, v) for v in list_android_mc_variants(obb, mc))
    from ..maps.mc_overrides import bound_variants_for_cpk
    for binding in provider.base_bindings:
        targets.update((binding.mc_id, v) for v in bound_variants_for_cpk(
            builds, binding.entry, mc_id=binding.mc_id, source_identity=binding.chapter))
    return sorted(targets)
