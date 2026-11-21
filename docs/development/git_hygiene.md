# Git hygiene and generated-file assessment

[Documentation home](../README.md) · [Development index](README.md) · [Handoff rules](handoff.md)

Assessment snapshot: **2026-11-21**. Scope: the FFOracle repository containing
`ffd_toolkit.py`. Sibling projects and local workspace notes have their own
repository boundaries. This update removes no working source assets or reviewed
annotation data.

## Ignore or keep local

| Files/output | Rule or handling | Reason |
| --- | --- | --- |
| Python bytecode, environments and build products | Existing bytecode/build/environment rules | Reproducible local state |
| `.ffd_toolkit_config.json` | Existing configuration exclusion | Stores source/interpreter paths and recent projects |
| `local/`, `HANDOFF.local.md` | Root-only exclusions | Optional private machine notes |
| `*.ffdproj` | Project-file exclusion | Stores absolute-path fallbacks and can embed game content |
| `*.ffsave` | Save-file exclusion | Local gameplay/reproduction state; reviewed synthetic fixtures need an intentional exception |
| APK, OBB, SP, JAR and JAM files | Archive-extension exclusions | Original game inputs and locally built application archives |
| `data/cache/` | Root cache exclusion, including graphics indexes/thumbnails | Disposable derived data; not authored annotations |
| `data/*.json.bak*`, `.corrupt*`, `.tmp` | Scoped safety-copy rules | Rotating backups, failed writes and repair evidence |
| `baked/`, `manual/`, `exports/` | Generated/local output directories | Can contain original game content and deployment artifacts |
| Detailed tileset audit, matching and writer JSONs | Write under ignored `local/` | Reproducible per-cell and per-map evidence. Keep findings and commands in the public guide. |
| `reports/gui_performance.json` | Exact default rerun filename | Routine local profiling output |
| Raw Mobile leftover audit output | Existing dated output-directory exclusion | Includes extracted source art and comparisons |
| `reports/tileset_genealogy/` local outputs | Existing nested `.gitignore` retained | Retail evidence, screenshots, caches and safety snapshots |

The archive exclusions do not imply that an arbitrary `.dat`, `.bin`, image or JSON
elsewhere is safe to publish. Review all new output. Do not ignore every PNG,
JSON, report or `data/` entry globally: that would hide future synthetic fixtures,
reviewed annotations, authored recipes and useful research documents.

## Keep tracked

- Parser/service/GUI code, tools, tests and synthetic conformance fixtures.
- End-user documentation, handoff/update rules, attribution and current specs.
- Canonical `data/cpk_to_mc_overrides.json`, `data/custom_palettes.json`,
  `data/mc_overrides.json` and other reviewed recipes/annotations.
- Approved and disabled tileset recipe files and their shared geometry rules.
  These are conversion instructions and source identities. The
  [tileset conversion guide](tileset_conversion_audit.md) records the findings
  and how to run the audit with separately supplied game files.
- Reviewed graphics performance baseline, updated measurement and validation JSONs
  dated 2026-11-21. These compact summaries are linked from the audit and reports
  index; they are distinct from disposable routine reruns.

## Existing tracked safety copies

The following three files were confirmed as generated safety copies:

| File | Assessment | Handling authorized for this update |
| --- | --- | --- |
| `data/cpk_to_mc_overrides.json.bak` | Older JSON safety copy, differs from current canonical data | Remove from Git's index; retain on disk/history |
| `data/custom_palettes.json.bak` | Older JSON safety copy, differs from current canonical data | Remove from Git's index; retain on disk/history |
| `data/custom_palettes.json.corrupt` | Invalid JSON preserved from an interrupted/failed write | Remove from Git's index; retain on disk/history |

Use `git rm --cached` for these exact paths, not filesystem deletion. This does
not rewrite history or merge their contents into the current annotations. No
decision about discarding or regenerating their data is implied.

## Verify the boundary

Run from the repository root:

```sh
git status --short
git ls-files --others --exclude-standard
git check-ignore -v local/notes.md exports/example.png data/cache/graphics/example.json
git diff --cached --stat
python tools/docs_audit.py
```

Check that the private/output examples match ignore rules, the canonical JSONs
remain tracked, and reviewed reports/docs are visible. `git diff --cached` should
show only the files intended for the current commit. Verify that an untracked
safety copy still exists locally after an index-only removal.
