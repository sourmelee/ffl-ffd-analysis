# Technical debt and follow-up areas

[Documentation home](../README.md) · [Development index](README.md) · [Testing guide](testing_strategy.md)

Updated 2026-11-21. The original 2026-06-10 audit described an earlier codebase;
its "zero automated tests" and fixed tab/line counts are no longer current. The
items below distinguish known follow-ups from areas that need a fresh assessment.

## Known follow-ups

1. **Runtime coverage beyond model checks.** Character recolors and some conversion
   combinations still need pose-by-pose Android/FFSeraph validation. See
   [Character Lab](character_lab.md) and the [ports guide](ports.md).
2. **Partially overlapping views.** Specialized Items/Abilities/Jobs views overlap
   Data Browser; analyzer forms overlap Tool Runner. Proposed consolidations remain
   unapplied. Keep existing tabs until a separate interface decision is made; see
   the [graphics audit proposals](graphics_workbench_performance.md).
3. **Mixed evidence age.** Roadmaps, intake briefs and audit logs preserve useful
   history but can contain superseded gaps. Keep dates visible and update current
   format specifications when evidence changes.
4. **Local-output metadata.** Project files intentionally retain absolute-path
   fallbacks, bundled projects embed original source bytes, and reports may include
   source paths. Document these properties and review outputs before sharing; see
   [paths and sharing](../user_guide/resources_and_paths.md).
5. **Incomplete original Mobile coverage.** Six available scratchpads and retained
   Android material do not establish recovery of the missing chapter corpus.

## Areas needing a fresh code assessment

- Shared schemas and round-trip coverage for every baked format across its writer
  and downstream engine readers. Consult the current tests before treating an old
  missing-test claim as unresolved.
- Error reporting during partial bundle generation, particularly whether a table
  failure can leave a valid-looking but incomplete bundle.
- Remaining large GUI modules with domain logic mixed into Tk callbacks. Shared
  graphics services now remove substantial duplication, but the converters/maps
  have separate workflows and warrant individual review.
- Annotation sidecar versioning, validation, backup behavior and provenance.
  Preserve reviewed overrides during regeneration.
- Continued need for both heuristic and engine-derived map parser paths, and
  explicit documentation of their disagreement surface.

The [refactoring candidates](refactoring_candidates.md),
[contradiction audit](../reverse_engineering/contradictions.md) and
[roadmap](roadmap.md) retain the original context. Treat their old filenames,
sizes and missing-feature claims as prompts to inspect the current implementation.
