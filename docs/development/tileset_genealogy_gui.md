# Tileset Genealogy in the workbench

[Documentation home](../README.md) · [Section index](README.md)

Audit snapshot: 2026-10-21. **HIGH**: the GUI invokes the existing analysis CLI;
the analyzer's evidence rules and limitations remain authoritative. Sources:
`ffd/tileset_genealogy/tab.py`, `gui_model.py`, `tools/tileset_genealogy.py`.

Open **Analysis → Tileset Genealogy** in FFOracle's sidebar. This is a separate
view from the Sprite Converter. It supports running analyses and inspecting
existing reports without requiring the source collections to be loaded first.

## Run an analysis

Choose **Loaded project** to use the scratchpad paths and original slot labels
from Project → Files, plus the loaded Android OBB or asset-folder path. The
analyzer reads these files from disk in its own background process. Alternatively,
choose **Choose files** and select a scratchpad folder, individual `.sp` files,
and optionally an Android OBB or decoded asset folder. An incomplete collection
is supported. Selecting files here does not alter the loaded FFOracle project.

| Analysis | Result |
| --- | --- |
| Inventory | Available chapters, sheets, cells, native palettes and existing mapping evidence |
| Families and palettes | Exact artwork, reordered cells, subset/superset candidates and palette-pattern evidence |
| Leave one chapter out | Genuine donor coverage after excluding a target chapter; blank target means all available chapters |
| Map correspondence | Map-pair proposals and coordinate evidence, with uncertainty retained |
| Fuzzy tile review | Approximate redraw candidates after the Mobile exact/palette passes |
| Independent map assessment | Source-bound assessment of a saved fuzzy report against independent map confirmations |

The form shows the options relevant to the selected analysis. Chapter names are
the original filename stems, such as `Chapter3`. Independent map assessment
requires a saved fuzzy report made from the same source artifacts and identities.
Opening a fuzzy report fills that input automatically; **Use opened report**
can fill it again. The map-confirmation file is optional. Its absence does not
make generated map proposals into confirmed identities.

Choose an output folder and press **Run analysis**. Each run receives fresh JSON,
Markdown and optional review-directory names. Existing outputs are preserved.
Derived fingerprints share a disposable cache inside the output folder. The
original sources, mapping evidence and FFOracle source directories are protected
by the same output guards as the CLI. No new dependencies are introduced.

The workbench remains interactive during analysis. **Run log** shows progress
and errors. **Stop** cancels the process; cancelled or failed runs do not replace
the opened report. A cancelled run may leave partial derived output, which is
never treated as a completed report. **Open output folder** reveals the saved
files. If the loaded project sources change during a project-based run, that
run is stopped. Closing the view/window stops its worker and cancels its timers.

Original source paths are preserved, including bundled-project paths. Reloading
or closing a bundled project can delete its temporary sources. Saved context
assessment also binds source paths: a report made from a deleted bundle extraction
cannot be assumed to bind a different extraction. Use stable source paths for
long-lived source-bound evidence.

## Browse a report

Successful analyses open **Browse report** automatically. **Open report** also
opens saved genealogy JSON without rereading game data. Choose a section to
inspect families, canonical tiles, native occurrences, sheet relations, palettes,
Android links, fuzzy candidates, map observations, donor coverage, source records,
manual evidence, disagreements or policy/provenance metadata, as present in the
report. **Report summary** contains the analyzer's human-readable summary.

Filter by identifiers, chapter, status, confidence or evidence. Results are
paginated in groups of 250. Search indexes bounded metadata and sampled nested
references; it does not promise exhaustive text search through every nested
alternative. **Find linked ID** finds an exact referenced record in the report.
Selecting a row displays its evidence and provenance without modifying it.
Very large detail previews are shortened, with an explicit notice; the saved
JSON retains the complete record.

Report parsing, search and detail formatting run off the Tk event loop. The
browser keeps source records by reference and builds bounded search text lazily,
avoiding a second serialized copy of large genealogy graphs. Invalid reports
produce an error and retain the previously opened report. Browsing a saved
report does not revalidate it against today's source files; **Independent map
assessment** performs the existing source-binding checks when run.

Local retail validation opened the 326 MB genealogy report in about six seconds.
Python's JSON decoder can briefly pause the interface on graphs of that size
even when called from a background thread. Analysis itself runs in a separate
process. The six-chapter retail inventory completed through the GUI in about
64 seconds; timings depend on the machine and input collection.

## Visual reviews

Enable **Generate visual review images** when running an analysis that supports
them. **Visual reviews** lists the generated images and displays them using the
workbench's zoom/scroll viewer. A zero review limit can produce an empty image
list. Leave-one-out produces donor evidence rather than review PNGs.

**Open review folder** opens an existing set. Images are read from its `index.json`
or, when no index exists, from the folder's PNG files. Index entries must resolve
to existing PNGs inside that folder. The review label shows the selected folder;
opening a JSON alone does not claim an unrelated image directory belongs to it.

## Preservation boundary

**HIGH**: this GUI adds no matching, conversion or reconstruction semantics.
All six modes use the existing CLI and current thresholds. It writes derived
reports/cache/review material only. Human overrides, cell remaps, custom palettes,
saved builds, converter priority, parsers and oracle vectors are unchanged.

Similarity scores remain similarities, not historical probabilities. Fuzzy and
unconfirmed map proposals remain review material; opening or selecting them
does not approve them. Manual disagreements and ambiguity remain visible.
Android-derived pixels and reconstructed palettes retain their reconstruction
provenance. There is no mapping editor, map-confirmation authoring action,
`.sp` writer or automatic recovery action in this view.

## Validation

`tests/test_tileset_genealogy_gui_model.py` exercises source/output planning,
all six report schemas, complete evidence preservation and bounded search.
`tests/test_tileset_genealogy_gui.py` exercises the actual Tk widgets, background
loading/filtering, mode controls, subprocess lifecycle and review images; native
widget tests skip when Tk/ImageTk or a display is unavailable. The genealogy
analysis tests remain the specification for matching and donor isolation.
