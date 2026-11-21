# Research reports and measurements

[Documentation home](../docs/README.md) · [Research evidence](../docs/reverse_engineering/README.md)

Reports describe a dated source corpus or validation run. They are not a live
inventory of every engine build. Generated overlays, review galleries and original
assets referenced by older reports are not necessarily distributed with this
repository.

| Report | Scope |
| --- | --- |
| [Approved graphics coverage](<Approved graphics coverage.md>) | Reviewed conversions and their scope limits |
| [Mobile-to-Android graphics audit](<Mobile to Android graphics audit.md>) | Donor candidates, unchanged art and follow-up comparisons |
| [Graphics workbench audit](../docs/development/graphics_workbench_performance.md) | 2026-11-21 usability changes, measurements, cache bounds and remaining limits |
| [Baseline measurements](gui_performance_baseline_2026-11-21.json) | Raw local timings before the workbench change |
| [Updated measurements](gui_performance_after_2026-11-21.json) | Raw local timings after the change |
| [Validation record](gui_performance_validation_2026-11-21.json) | Tests, checked views and the bounded validation scope |
| [Mobile leftover investigation](../docs/reverse_engineering/mobile_leftovers_2026-11-21.md) | OBB/SP coverage, exact retained assets and reconstruction limits |
| [Tileset expansion and audit](../docs/development/tileset_conversion_audit.md) | Approved and draft recipes across the 171-sheet unified review, including palette and geometry evidence |

For reproducible current commands, follow the linked guide and its input
requirements. Keep source hashes and source/variant identities with newly
generated results; review machine paths before sharing exports.

The tileset conversion guide records the findings and commands for regenerating
detailed JSON and map-stack evidence under `local/`.
