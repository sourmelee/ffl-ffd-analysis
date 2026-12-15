# Character Workshop Creator

[Graphics user guide](../user_guide/graphics.md#character-creator) · [Workshop research](character_workshop.md)

The Creator uses a custom asset namespace. It loads the local Workshop
blank-body pack when that pack is installed. Fresh checkouts use the
original indexed bodies defined in `ffd/character_workshop/creator_bodies.py`.
The five body types are Standard, Slim, Broad, Tall and Compact. The Creator
also accepts custom body packs and opens existing `.ffbody` files.

`starter_wardrobe.py` defines 27 stable named item families with categories,
wardrobes, palette choices, equipment slots, render layers and versioned
artwork identities. Per-pose artwork is rendered from original drawing
instructions, using cell-local anchors and the custom indexed body
silhouette. `creator_model.py` handles equipment state, fit, corrections
and serialization without Tk. `creator_view.py` hosts the inventory and
pose editor. The existing Workshop census, semantic research and recipe
workflows continue to use their existing sources and storage.

## Coverage

| Category | Items | Complete | Missing one ground cell per sheet |
| --- | ---: | ---: | ---: |
| Hair | 5 | 5 | 0 |
| Face | 4 | 4 | 0 |
| Tops | 4 | 0 | 4 |
| Bottoms | 3 | 0 | 3 |
| Outfits | 2 | 0 | 2 |
| Footwear | 3 | 0 | 3 |
| Headgear | 2 | 2 | 0 |
| Accessories | 4 | 0 | 4 |

These are authoring layouts. Field has 30 cells, including front, back and
side directions and walking poses. Battle has 14 cells with attacks, hit,
casts, steps and ground. At the default fit, 11 families cover both grids
and 16 cover 29/30 field and 13/14 battle cells on all five bundled bodies.
A face is intentionally transparent from behind. A fit that pushes the item
outside a cell reports that item as missing in that cell. Edit the cell to
create a project-local correction. Corrections apply to the item's selected
palette and offsets. Changing bodies clears corrections and base artwork
from the previous body. Undo restores the previous body and its edits.

Palettes include Ink, Copper, Silver, Moss, Lagoon, Mulberry, Ocean, Sand,
Coal and Saffron. Each item lists two or three of these palettes. The
body choices are Mannequin, Clay, Amber and Umber. Four presets use the same
equipment operations as individual items.

## Project and PNG output

A `.ffchar` is an editable ZIP with a `character.json` manifest, embedded
`.ffbody`, hashed field and battle artwork snapshots for equipped items,
pose coverage, and hashed pose corrections. The project records stable IDs,
item revisions, palettes and offsets and validates the expected wardrobe
revision on load. The body embeds its indexed sources and manual artwork
layers. There is no dependency on the external blank-body pack after saving.

The compositor draws wardrobe parts in equipment order within each existing
BodyProject layer. Visible manual artwork sits above the wardrobe art in
that layer. Export writes one transparent 80 × 144 field or 112 × 48 battle
PNG to a new file. These exports use the custom 16 × 24 cells. Runtime
mapping and compatibility require platform-specific validation.

## Retail reference wardrobe

Audit snapshot: 2026-12-15.

The Creator can list a second wardrobe of original Mobile pixels. The default
build cuts every census-bound Mobile battle job sheet into layers by palette
index role (recreation kit M3, [roles and review](recreation_kit.md#m3-status-2026-12-14)):

```sh
python tools/character_retail_wardrobe.py                 # layer wardrobe (default)
python tools/character_retail_wardrobe.py --source components --library local/character_component_library.json --mobile ../Mobile/Scratchpads --android ../Android/proper_obb
```

The Creator reads `local/character_retail_wardrobe.json` when present. Each job
sheet (and body cut) gives up to four items under **Retail body**, **Retail
identity** (hair), **Retail outfit** and **Retail prop**, grouped in **Retail ·
<job>** wardrobes. An item is one indexed drawing; its variants are palettes,
so choosing a variant is a ramp swap of the original pixels:

- `<member> colours` — the eight member colour schemes Mobile ships on every
  job sheet, including the other body cut's members (marked "other cut");
- `Android fit · <member>` (outfits) — that member's colours snapped to the
  Android `fldchr{job}_{member}` sheet's 32 most common colours;
- `Ramp · <name>` — every named custom ramp in `local/recreation/ramps.json`
  (`python tools/recreation.py ramp NAME GROUP-OR-ROLE #rrggbb …`, then rebuild).

Mixing items of one drawing (for example a body in Sol's colours, hair in
Sarah's and an outfit fitted to Glaive's Android sheet) recombines the original
drawing exactly; items of different jobs follow different poses and will not
line up.

**HIGH — implementation (`ffd/character_workshop/retail_wardrobe.py`,
`tests/test_character_workshop_retail.py`):** schema
`fforacle.character_workshop.retail_wardrobe/1`, `retail` namespace. Items
carry either RGBA cells per variant (component build) or `indexed` cells plus a
`palette` per variant (layer build). Items paint battle cells only; field poses
report them as missing. Saving a `.ffchar` stays refused while a retail item is
equipped. **Export PNG…** is allowed only into the local working folder
(`Python/local/`), and writes a `.retail.json` sidecar
(`fforacle.character_workshop.retail_export/1`) naming each item, variant,
status and source; when every retail item comes from one drawing it also holds
the composition recipe (`fforacle.recreation.composition/1`) that rebuilds the
sheet. `tools/recreation.py compose --from <sidecar>` turns that into a
disabled Ports recipe for the recreation gallery. Retail exports must not be
distributed.

**HIGH — recipe fidelity:** rendering a sidecar's composition through
`ffd/recreation/compose.py` reproduced the Creator's retail pixels exactly in a
2026-12-15 check (3,946 of 3,946 pixels, Warrior sheet, mixed variants), and the
Ports conversion of the recipe kept the approved recipe's frame mapping.

**MEDIUM — cell correspondence:** cells are placed by position on the Mobile
7 × 2 battle grid, which has the Creator's battle size. No native record names
the Creator poses, so check any item you rely on. The retail body layer sits on
the Clothing layer above the Creator body, so the custom body can show at the
edges of the original silhouette.

**MEDIUM/LOW — roles:** an item is `reviewed` only when every index it uses has
a reviewed role in `local/recreation/layer_labels.json`; until then roles are
M3 suggestions (hats and hoods can land in hair). Re-run the wardrobe build
after labelling.

**LOW — Android fit:** snapping keeps the Mobile colour structure; it cannot add
details Android recoloured differently (Android Alba's White Mage trim is red,
her Mobile palette has none).

The 2026-12-15 local build produced 86 items (31 body, 24 hair, 31 outfit) with
852 variants from 31 battle job sheets; 2 items were fully reviewed. The older
component build (27 items, 115 variants) is kept as
`local/character_retail_wardrobe_components_2026-12-14.json`. Field sheets are
not in the wardrobe: the Creator's field poses are not yet mapped to Mobile's
80 × 144 field grid.

## Source reference review

**Source references…** uses the Workshop's native census to index party and
guest sheet bindings, explicit Mobile NPC bindings, and Android type-0 map
actors. Android's map records can also bind objects. A reference includes
only frames tied to the same native record as that role. A single physical
sheet can be listed under both party and map actor when the source includes
both bindings. Template and dimension-only layout guesses do not enter the
queue.

The source viewer opens the current local source in memory and shows a mask
outline over its frame. Saving requires an explicit decision, reviewer and
rationale. The viewer reopens the source before writing an append-only
sidecar below `local/character_workshop/source_reference_reviews/`. The
sidecar binds to a specific appearance role, native frame evidence and mask
revision. Conflicting decisions are reported. This schema is separate from
mask decisions consumed by ranking and from the conversion recipe catalog.

From `Python/`:

```sh
python tools/character_workshop.py source-coverage --report local/character_workshop_native_census_2026-12-11.json --out local/source-reference-coverage.json
```

The command checks each source against its recorded hash and reports
appearance, frame and mask counts by platform, source and role. The local
scan on 2026-12-11 verified six Mobile scratchpads and one Android source.

| Binding | Platform | Appearance references | Frame references | Mask references |
| --- | --- | ---: | ---: | ---: |
| Party and guests | Mobile | 614 | 9,722 | 9,730 |
| Party and guests | Android | 242 | 2,738 | 2,743 |
| Explicit NPC | Mobile | 448 | 4,546 | 4,860 |
| Map actor | Android | 319 | 4,933 | 3,499 |

These are source occurrence and role counts, which can include the same
character across chapters or palettes. There were 954 Mobile and 101
Android occurrences outside these bindings. All listed mask references
were pending in this run.
