# Formats and behavior

[Documentation home](../README.md) · [Research workflows](../user_guide/research_workflows.md) · [Evidence index](../reverse_engineering/README.md)

Specifications cover both binary structures and recovered runtime behavior.
Read each document's platform, confidence and source citations. Android and
Mobile share structures but also have important differences.

## Graphics and animation

| Topic | Specification |
| --- | --- |
| Sprite containers, IC, ICP and INP textures | [Sprites and images](sprites.md) |
| Animation records and party poses | [Animations](animations.md) |
| Mobile packs, palettes, backgrounds and field rendering | [Mobile graphics](mobile_graphics.md) |
| Native field/effect lifecycle and rendering | [Effects](effects.md) |
| Mobile battle effects and Android pairing | [Mobile effects](mobile_effects.md) |
| Tileset indexes and palettes | [Tilesets](tilesets.md) |
| Battle actor poses, movement and effect binding | [Battle presentation](battle_presentation.md) |

Practical tools: [graphics browsing](../user_guide/graphics.md),
[Character Lab](../development/character_lab.md),
[Mobile leftovers](../reverse_engineering/mobile_leftovers_2026-11-21.md).

## World, field and scripts

- [Maps](maps.md): headers, layers, chips, rendering, minimap, HUD and transitions.
- [Events](events.md): script layout, opcodes and field VM behavior.
- [World Map](world_map.md): op 0xaa's place list, view and drawing.
- [Field constants](field_constant.md): reserved flags, variables and common events.
- [Mobile runtime](mobile_runtime.md): preservation models and Android deltas.

Practical tools: [Linked Maps](../development/linked_maps.md),
[tile inspector](../development/tile_inspector.md),
[genealogy](../development/tileset_genealogy_gui.md).

## Battle and progression

- [Battle data](battles.md) and [enemy AI](ai.md).
- [Battle scripts](battle_scripts.md): `bsc.dat` and its VM.
- [Battle resolution](battle_resolution.md): targeting, hit/damage/status,
  scheduling, reactions and escape.
- [Battle menu](battle_menu.md): commands, lists and target selection.
- [Jobs, characters and abilities](jobs.md).
- [Job progression](job_progression.md): AP, levels, abilities and slots.
- [Items](items.md).
- [Shops](shops.md): money, bags and buy/sell rules.

## Menus, saves, text and audio

- [Ability, Job and Formation screens](ability_job.md).
- [Equipment](equipment.md): equip rules, sorting, Optimal and previews.
- [Field item/magic use](field_use.md).
- [Help and menu touch handling](help.md).
- [Original saves](saves.md).
- [Text and message containers](text.md).
- [Text layout and font rendering](text_layout.md).
- [Menu text and layout.dat](menu_text.md).
- [Battle text and windows](battle_text.md).
- [Audio](audio.md).

## Archives and generated bundles

Archive/container readers are described in the
[package reference](../reference/toolkit_reference.md#containers).
For generated FFSmith bundles, use the
[authoritative bundle specification](../architecture/asset_pipeline.md).
The [resource guide](../user_guide/resources_and_paths.md) distinguishes original
inputs, project metadata, generated overlays and disposable caches.
