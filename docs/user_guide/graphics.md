# Graphics browsing and exports

[Documentation home](../README.md) · [User guides](README.md) · [Graphics formats](../formats/README.md#graphics-and-animation)

## Find an asset

The shared gallery is used by **Graphics → Characters / Battle Effects**,
**World → Tilesets / Backgrounds**, and **Game data → Monsters**. Existing
navigation entries remain separate. Load sources in **Files**, then choose **Mobile + retained OBB art** or
**Android** using the gallery's own platform controls. Other views may use their
own selectors or follow the workbench platform.

Search using multiple terms and filter by source chapter. Rows retain their
source, pack/entry or filename and palette identity; equal IDs in different
chapters are not collapsed. Android's retained Mobile-format material appears as
a separate source where supported. Backgrounds can include composed frame-zero
previews as well as raw sheets.

Thumbnails fill incrementally in **40-item pages**. Use previous/next controls or
Ctrl+PageUp / Ctrl+PageDown to page through results. Selecting an asset loads its
preview and available metadata without decoding every catalog image first.

Character and job labels help interpretation, but a stored palette does not
establish campaign availability. Monster records show the actual model/palette
relationship and decoded fields available for that source. Check the source and
record metadata before combining results across platforms.

## Inspect and compare

The preview supports integer nearest-neighbor zoom, **1:1**, **Fit**, background
choices, local mouse-wheel scrolling and middle-button panning. Hover to inspect
the source pixel's coordinates and RGBA value; use the copy control to retain it.
Only the visible image region is drawn at large zoom levels.

Pin a preview to keep a snapshot while selecting another asset or switching
platform. Comparison reports exact RGBA equality for equally sized images. It
does not infer palette correspondence, compensate for scaling or prove that two
images serve the same gameplay role.

## Save research output

- Save the selected full image as PNG from the preview controls.
- Export the filtered catalog as CSV to preserve asset identities and available
  metadata without decoding every image.
- Export a contact sheet for the **current filtered page**. This is deliberately
  bounded rather than rendering the entire catalog at once.

Use a separate output folder and review metadata for local source paths before
sharing it. See [resources and sharing](resources_and_paths.md).

## Animations and effects

**Graphics → Animation** offers searchable sheet selection and known native
Mobile field-member and standard job battle sequences. Where ownership is known,
the view shows recorded key durations and native loop/terminal behavior. Unknown
NPC or arbitrary-sheet ownership remains exploratory; manual cell grids are a
viewing aid rather than proof of an original sequence.

Export a frame PNG or a bounded animation strip. A strip is a sequence of images,
not a replacement for the animation's timing/loop metadata. Refer to
[animations](../formats/animations.md) and
[Mobile graphics](../formats/mobile_graphics.md) for the underlying structures.

**Graphics → Effect Player** provides effect playback, layers and inspection using
the existing effect services. Playback and background prebuffering stop when the
view is hidden. Its cached frames are bounded; large effects may not fit entirely
in the prebuffer. Read [effects](../formats/effects.md) and
[Mobile effects](../formats/mobile_effects.md) before interpreting a render as a
native-engine result.

## Palettes, editing and responsiveness

For editable character palettes and layout conversion, use
**Ports → Character Lab (experimental)** and its
[step-by-step guide](../development/character_lab.md). For tile conversion and
manual mapping, use **Ports → Sprite Converter** and the
[tileset review guide](../development/tileset_review.md).

The galleries use bounded memory and optional disk caches. Toggle **Disk cache**
or use **Clear caches** in a gallery if needed. Clearing derived caches retains
loaded sources and reviewed annotations. See the
[performance audit](../development/graphics_workbench_performance.md) for measured
changes, cache bounds, tested views and limitations. It also lists potential tab
mergers for future review; none are applied by this update.

## Character Creator

Open **Graphics → Character Workshop → Character Creator**. Five blank bodies
and 27 items from four original Workshop wardrobes are available on launch.
Choose a body type and skin palette. Select an outfit preset or click
individual inventory rows to equip them. Filter by category, wardrobe or
name. Click an equipped item to recolor, rename, adjust its fit, mark it as a
favorite or remove it. Favorites persist in FFOracle's local settings. Recent
lists the items used in this window. Robes and long coats occupy both
clothing slots.

Switch between **Field** and **Battle** and use the pose list, **Play** or
**Full sheet** to inspect your character. The preview counts poses with
missing art and names the missing items for the current cell. Use **Edit
pose…** to paint or erase pixels on the selected item in that cell. **Reset
pose** restores the generated art for that palette and offset.

**Save** stores an editable `.ffchar`. **Export PNG…** renders the selected
field or battle sheet at its authoring resolution. Both default to
`local/character_workshop/characters/`. Use **Open…** to start with an
existing `.ffbody` and carry over its custom layers. The original file stays
available in the [Custom body editor](../development/character_body_editor.md).
See the [Creator implementation and coverage](../development/character_creator.md)
for file formats and supported poses.

### Source reference review

Open **Source references…** from the Character Creator. The window uses the
Workshop's open native census. Choose **Open native census…** to select a
different one. Filter by platform, binding type or decision. Search can
find a party member, model, map or event. Select an appearance, then a frame
and mask to see the outline over the source frame.

Enter a reviewer and rationale and choose a decision before saving. The
decision records your assessment of that source mask. Android map actors
include object events and have their own filter. The clothing inventory
and sprite-sheet exports use custom artwork.
