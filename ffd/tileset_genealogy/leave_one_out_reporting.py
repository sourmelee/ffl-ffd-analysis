"""Readable held-out coverage, explicitly separating recovery and candidates."""


def markdown_leave_one_out(report):
    results = report["leave_one_out"]["results"]
    rows = "\n".join(
        f"| {r['target_chapter']} | {r['summary']['unique_visible_tiles']} | "
        f"{r['summary']['exact_other_mobile']} | {r['summary']['mobile_geometry_repaletted']} | "
        f"{r['summary']['android_derived']} | {r['summary']['unresolved']} | "
        f"{r['summary']['native_palettes_found_elsewhere']}/{r['summary']['unique_native_palette_tables']} |"
        for r in results)
    exclusions = "\n".join(f"- `{r['target_chapter']}`: excluded {', '.join(r['excluded_chapters'])}; "
        f"{len(r['donor_chapters'])} remaining Mobile source chapters; "
        f"Android: `{r['android_assessment']}`." for r in results)
    warnings = "\n".join(f"- `{w['source']}` ({w['stage']}): {w['message']}"
                         for w in report["warnings"][:20]) or "- None."
    return f"""# Leave-one-chapter-out tileset coverage — milestone 3

This is a held-out validation experiment. The withheld chapter supplies evaluation
queries, never donor material. No tiles, palettes, maps or chapter files are written.
Coverage does not establish historical cell placement or recover a missing layout.

## Unique visible RGBA tile classes per target chapter

| Excluded target | Unique tiles | Exact other Mobile | Mobile recolour candidates | Android-derived candidates | Unresolved | Native tables elsewhere/total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
{rows}

Each row partitions distinct nontransparent RGBA classes across native palettes.
JSON also reports cell-occurrence-weighted counts, target references, all donor
alternatives and complete native-palette table results. Cross-row totals count
each evaluation fold independently; they are not a count of globally unique tiles.

## Exclusion audit

{exclusions}

Donor indexes are rebuilt from remaining Mobile sources before inspecting their
palette metadata. All aliases with the target source hash or path are excluded.
Full-corpus family conclusions, manual mappings, custom palettes and saved builds
do not enter donor discovery. Every donor occurrence is retained; duplicates stay
ambiguous instead of being assigned to a target cell.

## Preservation interpretation

- **Exact other Mobile**: visible pixels survive unchanged in remaining Mobile
  material (`GENUINE_OTHER_MOBILE`). This is material survival, not unique cell identity.
- **Mobile recolour candidates**: drawing colour-partition and alpha survive,
  while palette application or reconstruction remains required
  (`MOBILE_GEOMETRY_REPALETTED`). No target palette values are synthesized or copied.
- **Android-derived candidates**: explicit 32px-to-16px nearest-neighbour
  projections match pixels or topology. These remain `ANDROID_DERIVED`, even on
  exact projected pixel equality. Geometry-only projected matches also require
  palette work. This is a limited evaluation reference, not general Android redraw matching.
- **Unresolved**: no implemented donor method found support. Fuzzy/manual/map
  reconstruction is not assessed, so this is not proof of impossibility.

Native palette-table survival is measured separately. An equal full ordered table
does not establish compatibility with a donor tile's indices. Reordered colour
tables and missing tables are distinguished in JSON. No authored palette becomes
native merely because a target query could use it.

Use `--mobile-only` to disable Android-derived evaluation. Target chapter names
must identify surviving readable source chapters; genuine absent chapters have
no ground-truth tiles against which this experiment can compute percentages.

## Warnings ({len(report['warnings'])})

{warnings}
"""
