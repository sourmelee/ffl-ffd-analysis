# Development, conversion and engine integration

[Documentation home](../README.md) · [User guides](../user_guide/README.md) · [Format index](../formats/README.md)

This collection includes practical research tools, native verification methods,
engine contracts and dated design studies. A contract's pinned vectors and scope
are its acceptance criteria; a roadmap or historical intake brief is not evidence
of current engine completion.

## Workbench and conversion tools

- [Character Lab](character_lab.md): experimental character palettes and conversion.
- [Character Workshop](character_workshop.md): source census, native layouts,
  mask review and future integration contracts.
- [Semantic component library](character_components.md): source audit, comparative
  extraction, component decisions, exploratory ranking and custom PNG recipes.
- [Party pose alignment](character_party_poses.md): source pose comparison,
  manual offsets, decisions and per-key coverage.
- [Custom body editor](character_body_editor.md): blank body packs, independent
  artwork layers, pose previews and local projects.
- [Ports](ports.md): port sets, conversion options and output writers.
- [Graphics performance audit](graphics_workbench_performance.md): measured
  improvements, cache bounds, validation and proposed tab consolidations.
- [Workbench overhaul](gui_overhaul.md): dated interface design and implementation phases.
- [Battle graphics engine notes](engine_notes_0_16.md): findings from the 0.16 batch.

## Maps, tilesets and reconstruction

[Mobile tileset conversion audit](tileset_conversion_audit.md) covers the
expanded catalog, shared geometry rules, remaining gaps and Android/FFSeraph
export commands.

| Task | Guide |
| --- | --- |
| Compare maps and inspect cells | [Linked Maps](linked_maps.md) · [Tile inspector](tile_inspector.md) |
| Find tile correspondences or seam problems | [Tileset matching](tileset_matching.md) · [Seam checker](seam_checker.md) |
| Review and share conversions | [Tileset review](tileset_review.md) · [Bundled recipes](tileset_recipes.md) |
| Review pending tilesets in animated map excerpts | [Visual tileset review queue](tileset_review_queue.md) |
| Review graphics and give recipe directions | [Unified graphics review](asset_review.md) |
| Plan the automated Mobile-asset recreation kit | [Recreation kit plan](recreation_kit.md) |
| Preview corrected field sheets and compare donor variants | [Field correction drafts](field_corrections.md) |
| Match every Mobile asset to Android, with measured confidence | [Correlation atlas](correlation.md) |
| Run cross-chapter genealogy | [GUI guide](tileset_genealogy_gui.md) · [Family analyzer](tileset_genealogy.md) |
| Understand palette-independent matching | [Palette genealogy](tileset_genealogy_palette.md) |
| Measure missing-chapter coverage | [Leave-one-chapter-out study](tileset_genealogy_leave_one_out.md) |
| Review redraw candidates | [Fuzzy matching](tileset_genealogy_fuzzy.md) |
| Use matching-map context | [Map context](tileset_genealogy_map_context.md) · [Seam reconstruction](seam_reconstruction.md) |
| Independently assess context | [Context assessment](tileset_genealogy_context_assessment.md) |
| Review event/entrance identity | [Event identity](tileset_genealogy_event_identity.md) · [Chapter 5 map 2000 review](tileset_genealogy_map2000_review.md) |
| Read a specific gap study | [Map 200 CPK9 review](map200_gap_review.md) |
| Choose stronger reconstruction evidence | [Reconstruction method](reconstruction_method.md) |

## Native oracles and verification

- [ARM oracle](arm_oracle.md): run original Android ARM64 routines under Unicorn.
- [JVM oracle](jvm_oracle.md): run the original Mobile JAR with the DoJa stub runtime.
- [Testing strategy](testing_strategy.md): fixtures, optional inputs, skips and GUI checks.
- [Conformance vectors](conformance_vectors.md): schemas, pinned hashes and cross-engine replay.

## Engine contracts and conformance

| Domain | Contract |
| --- | --- |
| Field runtime, event VM and whole frames | [Field/event contract](contract_ffseraph_event_vm.md) |
| Battle core | [Battle-core contract](contract_ffseraph_battle_core.md) |
| Field/battle transitions | [Battle handover](contract_battle_handover.md) |
| Original saves | [Save contract](contract_ffseraph_saves.md) |
| Field image effects | [Opcode 0x25](contract_opcode_0x25.md) |
| Equipment | [Equipment contract](contract_equipment.md) |
| Field items and magic | [Field-use contract](contract_field_use.md) |
| Ability, Job and Formation screens | [Ability/job contract](contract_ability_job.md) |
| Battle commands and target selection | [Battle-menu contract](contract_battle_menu.md) |
| Help and touch handling | [Help contract](contract_help.md) |

Also see [migration classifications](migration_notes.md), the dated
[battle-menu intake brief](intake_ffseraph_battle_menu.md), and the
[menus/UI survey](menus_ui_survey.md).

## Maintenance and planning

- [Handoff and update rules](handoff.md): current continuation context and what
  to include or omit from every update.
- [Git hygiene assessment](git_hygiene.md): generated/local exclusions, retained
  research files and safety-copy handling.
- [Roadmap](roadmap.md): planned work and dated milestones.
- [Technical debt](technical_debt.md): current follow-up areas and historical context.
- [Refactoring candidates](refactoring_candidates.md): possible restructuring,
  subject to checking whether a dated item still applies.

When changing behavior, update its specification, evidence and changelog together.
Run `python tools/docs_audit.py` to check local documentation links and workstation
references. Do not rewrite frozen conformance fixtures to make a documentation
cleanup pass; their pinned identities are part of the evidence.
