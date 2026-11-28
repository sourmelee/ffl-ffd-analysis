# Resources, paths and sharing

[Documentation home](../README.md) · [Getting started](getting_started.md) · [Research workflows](research_workflows.md)

## Which files do I need?

| Resource | Used for | Load or configure it |
| --- | --- | --- |
| Android `.obb` | Asset browsing, extraction, retained Mobile material and packaging | **File → Load .obb**; Tool Runner has a separate `main.obb` setting |
| Extracted Android asset folder | The same data without repeated archive extraction; retail analyses | **File → Load folder as Android assets**; set **Proper OBB folder** under Tool Runner's **Your files** |
| Android `.apk` or extracted APK folder | APK resources | **File** menu; it does not replace the OBB |
| Mobile `.sp` chapter files | Chapter-specific graphics, maps and tables | **File → Load .sp into slot** |
| Mobile `.jar` / `.jam` | Mobile application resources / metadata | **File** menu; configure the JAR separately for JVM tools |
| ARM64 `libjniproxy.so` | Run original Android routines in the ARM oracle | Tool Runner's **Your files**, `--so` where supported, or `FFD_LIBJNIPROXY` |
| Java JDK 11+ | Build/run the Mobile JVM oracle | Tool Runner's **Java** setting, `FFD_JAVA`, `JAVA_HOME` or the system search path |
| Original Android `save.bin` or FFSeraph `.ffsave` | Inspect or edit saves, and diagnose FFSeraph game data mismatches | **Project → Save Editor**. See [save editing](../formats/saves.md#editing-ffdformatssave_editpy-toolssave_editpy-workbench-save-editor). |

Original game files are not included. A generated replacement folder is usually
an overlay, not a complete asset collection. Keep its base source identity with
the research result.

## Path conventions

Commands in these guides run from the **repository root**. Paths such as
`data/`, `tools/` and `tests/` are relative to that root. Examples using
`/path/to/assets` are placeholders: substitute the actual location on your OS.
Quote command arguments containing spaces.

Some older tools search an optional sibling layout (`../Android/`,
`../Mobile/Scratchpads/`). You do not need to reproduce it. Prefer explicit
command options or the configuration controls. A tool's `--help` is the authority
for its accepted options; Tool Runner builds forms from those parsers.

Common environment variables are listed below. Support and precedence vary by
tool; these are not a global replacement for every command's explicit inputs.

| Variable | Meaning |
| --- | --- |
| `FFD_PROPER_OBB` | Extracted Android asset folder |
| `FFD_LIBJNIPROXY` | ARM64 native library |
| `FFD_BOOT`, `FFD_BSC`, `FFD_FORM`, `FFD_MSD` | Specific `boot_data.dat`, `bsc.dat`, `form.bin`, `system_message.msd` files |
| `FFD_OBB` | Retail OBB input for tools/tests that support it |
| `FFD_JAVA` | Java executable |
| `FFL_MOBILE_SP` | Scratchpad directory for Mobile tests that support it |
| `FFORACLE_GUI_CACHE` | Optional graphics cache directory |

Tool Runner saves explicit paths in `.ffd_toolkit_config.json`. A nonempty saved
path takes precedence over environment/default discovery for that setting.
Derived data-file paths use the configured proper-OBB folder when its file exists,
then a supported per-file environment variable. Configuration is local and ignored
by git.

## Projects and sharing

A lightweight `.ffdproj` records both relative paths and original absolute paths.
Loading tries the project-relative path first, then the original absolute path.
Keeping a project and its source folders in the same relative arrangement makes
it easier to move between machines. It still contains the old absolute path;
review the JSON before sharing it.

A bundled `.ffdproj` also embeds source bytes, and directory sources are zipped.
It can therefore include substantial original game content as well as local path
metadata. Use lightweight projects, source hashes, synthetic fixtures and reviewed
research exports for public collaboration rather than publishing bundles by
default. Port-set JSONs can also contain source path hints: review their `sources`
entries before sharing.

Research sidecars under `data/` include reviewed annotations, recipes and mapping
overrides. They are distinct from disposable caches. Back up annotation work
before editing it and retain evidence for manual overrides.

Keep machine-specific notes in ignored `local/` or `HANDOFF.local.md`, and use
`exports/` for local generated asset output when working inside the checkout.
Project/save files, original game archives, derived caches and rotating sidecar
safety copies are ignored. Canonical reviewed JSONs and deliberately reviewed
research reports remain tracked. See the [Git hygiene assessment](../development/git_hygiene.md)
and [portable handoff rules](../development/handoff.md).

## Graphics caches and exports

The graphics galleries keep bounded decoded-image/thumbnail caches in memory and
optional indexes/thumbnails on disk. The default disk location is
`data/cache/graphics/`; override it with `FFORACLE_GUI_CACHE`.

Use **Disk cache** to toggle disk use, and **Clear caches** to clear the shared
gallery caches. Clearing these derived files does not remove source archives or
reviewed sidecars. The disk cache is limited to 256 MiB / 4,096 managed files;
see [implementation bounds and caveats](../development/graphics_workbench_performance.md).

CSV catalogs, PNG exports, logs and analysis reports may contain source names or
paths. Select a separate output directory, retain the source identifiers needed
to reproduce a result, and review the output before making it public.
