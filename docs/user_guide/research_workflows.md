# Research workflows

[Documentation home](../README.md) · [User guides](README.md) · [Format index](../formats/README.md) · [Research evidence](../reverse_engineering/README.md)

## Following evidence

Start with a concrete question and record the **platform**, source archive or
chapter, file/pack name, record or entry ID, palette and source hash. A numeric ID
alone is insufficient across chapters or platforms.

Use the workbench to find a candidate, the format specification to understand its
fields, and the cited parser/native function or recorded vector to assess the
claim. Search the repository for the exact filename, function or opcode, for
example `rg -n "LoadMapInfo" docs ffd tools`.

| Evidence label | How to read it |
| --- | --- |
| Confirmed / HIGH | Read the cited evidence and its scope: a native-oracle comparison, corpus invariant or direct format observation. |
| Partial / MEDIUM | Some behavior is understood; check the documented missing cases and assumptions. |
| Inferred / LOW | A candidate relationship or heuristic, requiring independent confirmation. |
| Unverified | A proposal or implementation without enough validation for the stated behavior. |

Confidence and completion are separate: a narrowly confirmed layout does not
establish full runtime coverage. A pixel-identical decode does not prove animation
ownership, and a passing synthetic vector does not prove the whole campaign.
Consult the [confidence matrix](../reverse_engineering/confidence_matrix.md) and
[open questions](../reverse_engineering/unresolved_questions.md). Dated reports
remain useful evidence for their original inputs, even after later fixes.

## Graphics and retained Mobile assets

Load the Android OBB and available Mobile scratchpads. Browse a gallery, restrict
the source, and search by name, job, pack, ID or palette. Pin a candidate before
switching platform to compare its pixels and dimensions. Keep chapter-specific
variants separate. Export metadata with the result, rather than only a screenshot.

For Mobile material in Android, start with the
[retained-asset investigation](../reverse_engineering/mobile_leftovers_2026-11-21.md).
It distinguishes stored art absent from the available scratchpads, compositions
using retained pieces, and inferred reconstructions. Missing from six inspected
scratchpads does not mean missing from every Mobile release.

For recolors, follow [Character Lab](../development/character_lab.md). Preserve a
native palette version as a comparison, review automatic donor suggestions, and
inspect both field and battle/menu output where applicable. Record a recolor as
an edit; do not present it as recovered original artwork.

## Maps, events and tilesets

1. Open **World → Maps** and identify the map and its source. Use
   [Linked Maps](../development/linked_maps.md) and the
   [tile inspector](../development/tile_inspector.md) to follow cells to tilesets.
2. Inspect event scripts and cross-references in **Script Tools** or **Event
   Scripts**. Read [maps](../formats/maps.md), [events](../formats/events.md) and
   [field constants](../formats/field_constant.md) together when tracing behavior.
3. Use **Analysis → Tileset Genealogy** for source families, palette-independent
   relationships, coverage and map-context review. Start with its
   [GUI guide](../development/tileset_genealogy_gui.md).
4. Keep visual matches, record identity and independently reviewed event evidence
   distinct. The [reconstruction method](../development/reconstruction_method.md)
   and [event identity guide](../development/tileset_genealogy_event_identity.md)
   explain the stronger checks.

## Game data and battle behavior

Use **Data Browser** for structured records and byte-level context, then the
specialized Items, Jobs, Abilities or Monsters view for domain-specific detail.
Follow [battle formats](../formats/README.md#battle-and-progression) from data
records into the runtime models. A displayed monster model/palette is a graphics
relationship, not the monster's level or full combat identity.

**Battle Sandbox** and recorded conformance vectors help reproduce individual
actions and rule boundaries. Live ARM oracles run original routines with chosen
inputs; follow the [ARM guide](../development/arm_oracle.md) and record library
identity and generation options. Engine implementers should use the
[contracts and conformance index](../development/README.md#engine-contracts-and-conformance).

For Mobile-specific behavior, consult [Mobile runtime](../formats/mobile_runtime.md)
and the [JVM guide](../development/jvm_oracle.md). Do not silently apply an Android
result to Mobile when a documented delta exists.

## Recording and sharing a finding

Include the question, source identities/hashes, selected records, reproduction
command or UI steps, observed result, confidence and remaining uncertainty. Cite
the relevant native function and parser/vector when available. Add negative
results too: they prevent repeating unsupported assumptions.

Use [discoveries](../reverse_engineering/discoveries.md) for findings and
[unresolved questions](../reverse_engineering/unresolved_questions.md) for gaps.
Update the corresponding format specification when a finding changes the current
interpretation. Historical audit numbers should retain their date and corpus.
Check [sharing guidance](resources_and_paths.md#projects-and-sharing) before
publishing project files, logs, extracted images or generated archives.
