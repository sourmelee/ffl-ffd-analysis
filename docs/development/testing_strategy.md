# Testing and reproducing results

[Documentation home](../README.md) · [Development index](README.md) · [Resources and paths](../user_guide/resources_and_paths.md)

Updated 2026-11-21. The original June audit's lack of automated tests is historical.
The repository now contains synthetic tests, recorded-vector replay, retail-data
checks, live native-oracle comparisons and display-dependent GUI checks. Their
requirements differ; report which tiers actually ran.

## Run checks

From the repository root containing `ffd_toolkit.py`:

```sh
python tools/docs_audit.py
python -m unittest discover -s tests
```

For a focused change, select an appropriate file with discovery:

```sh
python -m unittest discover -s tests -p test_graphics_workbench.py
python -m unittest discover -s tests -p test_effect_player.py
python -m unittest discover -s tests -p test_character_recolor.py
```

NumPy/Pillow and a working Tk installation are required for the full workbench
checks. Headless environments can run many parser/model tests, while tests that
construct windows require a usable display. Some older test modules also have
direct import dependencies: inspect their imports if discovery fails before a
skip can be reported.

## Understand the tiers

| Tier | Inputs | What it establishes |
| --- | --- | --- |
| Synthetic unit tests | Generated small records and controlled states | Structural invariants and selected rule boundaries |
| Recorded-vector replay | Committed `tests/fixtures/*_vectors.json` | Agreement with the recorded expectations for those cases |
| Retail corpus | Separately supplied game files | Invariants and relationships in that specific corpus |
| Live ARM oracle | `unicorn`, `pyelftools`, compatible ARM64 `libjniproxy.so` and family-specific inputs | Differential agreement with original Android routines for generated cases |
| Live JVM oracle | JDK 11+, Mobile JAR and family-specific scratchpads/resources | Agreement with original Mobile methods for selected cases |
| GUI smoke and interaction | Tk, display, dependencies and sometimes retail inputs | View construction and selected control/lifecycle behavior |
| Runtime validation | Android or an engine build with the relevant assets | Behavior and visual suitability beyond decoder/model checks |

Retail checks commonly use `FFD_BOOT`, `FFD_BSC`, `FFD_FORM`, `FFD_LIBJNIPROXY`,
`FFD_OBB` or optional sibling resource folders. Mobile tests can use `FFL_MOBILE_SP`;
live JVM tests use `FFL_JVM_TESTS=1`. Consult the individual test and the
[ARM](arm_oracle.md) / [JVM](jvm_oracle.md) guides for exact inputs and opt-ins.
Do not assume one environment variable is supported by every test.

## Follow a native result into an engine

Original native routine → oracle run → Python reference model → recorded synthetic
vectors → FFSmith/FFSeraph replay. The
[conformance guide](conformance_vectors.md) defines schemas, pinned identities and
the expected downstream checks. Keep source-library hashes, seeds and generator
options with results. Frozen fixtures should not be edited casually: changing
their bytes changes their pinned identity even when the parsed meaning appears
unchanged.

Mutation testing helps identify cases missing from a generator: a surviving
behavior-changing mutation is a reason to expand evidence, rather than adjust the
model simply to fit a fixture. See `tools/mutation_check.py --help`.

## Recent graphics validation

The 2026-11-21 workbench change profiled 14 views and ran a smoke check constructing
all 40 registered views. Targeted graphics/effects/recolor/data-browser/Mobile
field suites recorded 55 passes and one unavailable live-JVM skip. These are the
results of that bounded validation batch, **not a fresh complete-suite run**.
The [audit](graphics_workbench_performance.md) and
[validation record](../../reports/gui_performance_validation_2026-11-21.json)
identify its scope and limitations.

To reproduce local graphics measurements:

```sh
python tools/gui_performance_audit.py --out reports/gui_performance.json
python tools/gui_performance_audit.py --preview
```

This profiling helper currently discovers assets using the optional sibling
research layout. It is a development harness, not the general GUI loader; ordinary
workbench users can load sources from any location. Measurements depend on source
corpus, cache state and machine load.

## Report evidence precisely

Record the interpreter/dependencies, command, platform, source identities,
pass/fail/skip totals and reason for any skipped tier. A GUI smoke pass does not
exercise every command. Exact image comparison does not prove a palette's semantic
role or every pose. Campaign completion requires its own runtime evidence.

Keep additional checks proportional to the change. For documentation, the link
and path audit is the primary check; for a parser/model change, use relevant
synthetic/vector tests and the native/retail tier when available.
