# Character Workshop custom body editor

[Character Workshop](character_workshop.md) · [Component library](character_components.md)

To equip existing custom wardrobe items, open the
[Character Creator](../user_guide/graphics.md#character-creator). It can open
a saved `.ffbody` with its existing artwork layers as a base.

Open **Graphics → Character Workshop → Custom bodies**. The editor loads
`local/FFOracle-Blank-Bodies/Anchors.json` or the matching
`local/FFOracle-Blank-Bodies.zip` at startup when available. Choose
Standard, Slim, Broad, Tall or Compact. If your pack is elsewhere, use
**Import body pack…** and select its ZIP or `Anchors.json`.

The field and battle sheets appear next to the enlarged pose editor. Click a
cell in either preview or select a pose from the dropdown. Choose a layer
and draw with **Brush** or **Eraser**. The checkboxes beside the layer names
control visibility across both previews. Rear accessories and rear hair
are below the body. Clothing, front hair and front accessories are above it.
The Body layer retains the original template pixels.

- **Place PNG on pose…** loads a small custom PNG that fits within a
  16 × 24 cell. Click to set its top-left pixel on the chosen layer. The
  editor requires the PNG to fit within that pose.
- **Import layer sheet…** places a complete 80 × 144 field or 112 × 48
  battle PNG over the selected layer. Its transparent pixels preserve
  any artwork already on the layer.
- **Grid and attachment points** shows authoring guides. **Clear pose
  layer** clears only the selected cell and layer. **Undo edit** reverses
  a brush stroke, import, placement or clear operation.
- **Play poses** previews a field walk cycle in the selected direction
  or cycles the battle sheets in authoring order. Drawing or selecting
  another cell pauses playback. Artwork is specific to the cells edited
  or imported on that sheet, so check front, back and side poses separately.

**Save project** stores an editable `.ffbody` file in
`local/character_workshop/body_projects/`. Open it again with **Open
project…**. Each project embeds both original body sheets, their pose
rectangles and attachment points, the separate layer images, and layer
visibility. It can be opened without its template pack. Use **Save as…**
for a new copy. **Export sheet PNG…** renders the selected field or battle
sheet with its visible layers and no guides to a new file in the same folder.

The editor validates the custom pack schema and indexed body bases. Projects
use a separate custom schema and verify embedded body and artwork hashes on
load. The editor reads template packs, writes only custom project and PNG
outputs, and has no path to a reconstruction or Ports recipe writer. The
preview cycles use the authoring slots from the pack. Runtime animation and
conversion would require a separately validated export mapping.
