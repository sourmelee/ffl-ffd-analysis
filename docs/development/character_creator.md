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
