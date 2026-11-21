# Repository Relationships — FFOracle, FFSmith, FFSeraph

[Documentation home](../README.md) · [Section index](README.md)

*Rewritten 2026-09-22 when the project formerly called the "FFL / FFD Toolkit" took the name **FFOracle** (after release 0.10.0). Engine-side counterparts: `Engine/docs/architecture/repository_relationships.md` (FFSmith) and `FFSeraph/docs/PROJECT_RELATIONSHIPS.md`. If you are an agent entering any of the three repositories, this page tells you which one is authoritative for which kind of question.*

## The three projects

| | **FFOracle** (`Python/`) | **FFSmith** (`Engine/`) | **FFSeraph** (`FFSeraph/`) |
|---|---|---|---|
| Role | **Source of truth for recovered behaviour**: reverse engineering, executable specification, ARM-oracle validation, conversion, future modding backend | **Experimental / reference runtime** and broad gameplay prototype | **Intended final production engine** |
| Git | own repository (the directory containing `ffd_toolkit.py`) | own repo | own repo |
| Language | Python 3 (Unicorn for the ARM oracle) | C++ | C++17 |
| Reads original data | yes, every raw format | no — only FFOracle's baked bundles | yes, directly (by design) |
| Status (2026-09-22) | formats decoded; the battle system specified and ARM-verified routine by routine (`docs/formats/battle_resolution.md`) | 0.3.0: plays a story vertical slice (field, events, cutscenes, menus, ATB battles, audio, saves) with a documented approximation tail | 0.1.x: native research harness, original-format readers, battle-script subset |

### FFOracle — responsibilities

* raw-format decoding (OBB / scratchpad containers, maps, sprites, events, `boot_data`, `bsc.dat`, `form.bin`, messages, audio …);
* reverse engineering of engine behaviour from the Android `libjniproxy.so` (and the Mobile Java as corroboration);
* **ARM-oracle verification**: the original ARM64 routines run under Unicorn on synthetic state (`tools/arm_harness.py` and the `*_oracle.py` tools — permanent FFOracle infrastructure, `docs/development/arm_oracle.md`);
* **executable Python reference models** (`ffd/battle`, `ffd/bsc`, `ffd/jobs`, `ffd/shops`, …) — the readable specification;
* **synthetic, redistribution-safe acceptance vectors** (`tests/fixtures/*_vectors.json`) — the language-independent contract for the engines (`docs/development/conformance_vectors.md`);
* retail-data census and validation (every monster, script, formation);
* conversion, import and baking (`--bake-ffsmith`, Android export / OBB repack);
* confidence and contradiction tracking (`docs/reverse_engineering/`);
* eventually, editing / modding support (the GUI tabs and parsers are the seed of that SDK).

### FFSmith — what it is and what it is not

FFSmith has proven that much of FFD runs natively: field maps, rendering, movement, collision, NPCs, field events, cutscenes, dialogue, menus, battles, audio, save/load and a story vertical slice. It stays valuable as a runnable research engine, a regression / reference implementation, a source of proven field / UI / runtime techniques and a fast place to test integrations.

**Its historical approximations are not authoritative** where FFOracle has since recovered the original behaviour. FFSmith is evidence that an implementation *can work*, not evidence of what the original game *did*. `Engine/docs/architecture/ffsmith_status.md` ("Approximated / heuristic") lists its approximations; `docs/development/migration_notes.md` (this repo) marks the ones FFOracle has made obsolete.

### FFSeraph — the production target

FFSeraph should combine FFSmith's proven implementation breadth (where that behaviour is valid), FFOracle's recovered original mechanics, its own cleaner native architecture and direct original-format research, in a maintainable Windows / Linux / Steam Deck-oriented codebase. **FFSeraph should not have to reverse engineer systems FFOracle has already specified** — it implements the FFOracle spec and passes the FFOracle vectors. FFSeraph's own findings are welcome as contradiction reports (below).

## Authority — which project answers which question

| Question | Authoritative source | Notes |
|---|---|---|
| What did the original game do? (formats, formulas, RNG draw order, state machines, ordering, quirks) | **FFOracle**: `docs/formats/*.md` + the models in `ffd/` + the vectors | Confidence labels matter: **HIGH/ARM** = the original machine code was executed and matched byte for byte; MEDIUM = decompile-read; LOW = inference. |
| An FFSmith (or older FFOracle) behaviour disagrees with an FFOracle ARM-verified spec | **the FFOracle spec wins** unless new evidence from the original disproves it | Log the disagreement in `docs/reverse_engineering/contradictions.md`; never "fix" the spec to match an engine. |
| An FFSeraph finding disagrees with FFOracle | **the Android original decides** — re-check with the oracle | Either side can be wrong; record the outcome as a contradiction entry. |
| How do I parse / bake a file? | FFOracle parsers; baked-bundle spec `docs/architecture/asset_pipeline.md` | |
| Is a runtime technique proven to work (field, UI, audio, save plumbing)? | FFSmith | Proof of feasibility, not of fidelity. |
| Production architecture, platform services, packaging | FFSeraph | |
| Behaviour nobody has specified yet | nobody — **STILL NEEDS RE** in FFOracle (`docs/reverse_engineering/unresolved_questions.md`) | Engines may approximate, but must flag it. |

## Evidence hierarchy (shared by all three projects)

1. Android `libjniproxy.so` machine behaviour — the **ARM oracle**;
2. Android decompilation (`Decomp/…`; `fx:N` / `c:N` citations);
3. Android retail data and corpus behaviour;
4. Mobile engine / data corroboration;
5. FFV shared-engine evidence (`libff5lib.so`);
6. inference / Final Fantasy convention.

FFSmith's and FFSeraph's implementations are **not** on this list: an engine running something is evidence that the implementation works, never evidence of original behaviour.

## Information flow

```
original Android / Mobile evidence  (libjniproxy.so, decompile, retail data)
  → FFOracle discovery               (decompile reading, data census)
  → executable FFOracle model        (ffd/…, docs/formats/*.md)
  → ARM / corpus verification        (tools/*_oracle.py diff, corpus-*, tools/mutation_check.py)
  → portable acceptance vectors      (tests/fixtures/*_vectors.json + docs/development/conformance_vectors.md)
  → FFSmith reference implementation and/or FFSeraph production implementation
  → retail-data / story regression   (both engines)
```

Feedback runs the other way only as **questions**: an engine that observes something the spec does not explain files a contradiction; FFOracle settles it against the original.

**Testing pyramid.** original ARM routine → ARM oracle ↔ Python executable specification → portable synthetic vectors → FFSmith / FFSeraph native implementation → retail-data / story regression.

## Division of labour (2026-09-22)

| Who | Role |
|---|---|
| Opus / FFOracle | discover + prove (reverse engineering, executable spec, oracle, vectors, docs) |
| Codex / Astra | implement + refactor + integrate (engine ports, architecture) |
| FFSmith | prove broad runtime / game-flow concepts |
| FFSeraph | become the final clean engine |

## Compatibility names (kept deliberately after the rename)

The rename is a product / project rename; a technical namespace migration may follow later. Until then these keep their historical names: the Python package `ffd` and every import; the launcher `ffd_toolkit.py` (and `from ffd_toolkit import …`); every CLI flag (`--bake-ffsmith`, `--android-export`, `--compare`, …); `.ffdproj` (which records `toolkit_version`) and `.ffd_toolkit_config.json`; the baked-bundle formats and every path FFSmith / FFSeraph rely on; the GitHub repository name; and `docs/architecture/toolkit_status.md` (retitled, filename kept for links). Historical CHANGELOG entries and "toolkit 0.9.x" version stamps in older doc headers stay as written.

## Inputs (unversioned, machine-local)

The following paths describe the original optional research layout. They are not
required installation locations. Use [resource configuration](../user_guide/resources_and_paths.md)
to point FFOracle at files elsewhere. Decompiled source references identify
evidence files that are not distributed with this repository.

- `../Android/proper_obb/` — Colmines92-tool extraction of `main.obb`; the preferred bake/parse source. `../Android/main.obb` — decodable directly (`ffd/containers/obb.py`).
- `../Android/FF DIMENSIONS/lib/arm64-v8a/libjniproxy.so` — the binary the ARM oracle executes (the user's own copy; never committed).
- `../Mobile/Scratchpads/*.sp` — 6 dumped chapters (Chapter1/3/4/5, GladiatorHall, Online); 8 more are lost media.
- `../Mobile/Decompiled_Java_Classes/` — GuyPerfect's research base (class_16, class_20…).
- `../Decomp/FFV_FFD_compare/libjniproxy.so_new.c` — Android native decompile (~254K lines; `c:N`); `../Decomp/Functions/libjniproxy_c.c` — the FFSeraph export (`fx:N`); `libff5lib.so.c` — FFV Rosetta Stone.

## Versioned sidecars (in this repo, `data/`)

`mc_overrides.json` (per-map tileset annotations: engine-derived + user_confirmed), `cpk_to_mc.json` (SAD-matcher output), `cpk_to_mc_overrides.json` (manual cpk→mc picks), `custom_palettes.json` (hand-built Mobile palettes + tileset builds). These encode *human verification labor* — treat as data assets, never regenerate over `user_confirmed` entries.

Note: stale copies/backups of some sidecars exist at the **workspace root** (`../mc_overrides.json`, `../cpk_to_mc.json`, `cpk_to_mc - Copy.json`, `*_backup.json`, `.bak-*`) from before the sidecars moved into `Python/data/`. FFOracle only reads `Python/data/` (`FFData._data_dir`). The root copies are unreferenced — candidates for archival/deletion (see contradictions #8).

## Outputs

- FFSmith bundles (gitignored, user-baked) — spec in `asset_pipeline.md`.
- Acceptance vectors (`tests/fixtures/*_vectors.json`, synthetic only, committed) — consumed by the engines' conformance tests.
- `.ffdproj` project files (`ffd/project/serialize.py`) — GUI session state, light or bundled.
- Android-format exports of Mobile assets (`ffd/android_export/exporter.py`) and ICP re-encodes (modding path back into the OBB via `dict_to_obb`).

## Clean-room rule (all repositories)

Never commit APK / OBB files, Mobile scratchpads, extracted commercial graphics, music or other copyrighted game assets, full decompilation dumps, or locally generated baked bundles containing original content. The repositories hold clean-room code, documentation, format descriptions, parsers, tests with synthetic / minimal fixtures, schemas and legally appropriate metadata.

## Documentation map

- [Documentation home](../README.md): user guides, formats, evidence and reports.
- [Toolkit README](../../README.md) and [changelog](../../CHANGELOG.md): setup,
  capabilities and release history.
- [Format specifications](../formats/README.md): current recovered structures and behavior.
- [Research evidence](../reverse_engineering/README.md): findings, assumptions,
  confidence and unresolved questions, including dated audit history.
- [Development and engine contracts](../development/README.md): reproducible
  oracles, conformance vectors, conversion tools and implementation handoffs.

Older workspace handoffs and local notes are historical working material, not
required reading or distributed setup dependencies. Relevant findings belong in
this documentation tree with source citations and confidence labels.
