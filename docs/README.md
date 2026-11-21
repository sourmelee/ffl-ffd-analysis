# FFOracle documentation

[Toolkit README](../README.md) · [Getting started](user_guide/getting_started.md) · [Research workflows](user_guide/research_workflows.md) · [Changelog](../CHANGELOG.md)

Use this archive to inspect assets, understand file formats, trace recovered
engine behavior and reproduce findings. Original game files are supplied
separately; reading the archive does not require a local game installation.

## Start with your question

| Goal | Entry point |
| --- | --- |
| Install FFOracle and load assets | [Getting started](user_guide/getting_started.md) |
| Find files, configure tools or share a project | [Resources, paths and sharing](user_guide/resources_and_paths.md) |
| Browse, compare and export graphics | [Graphics guide](user_guide/graphics.md) |
| Recolor or convert character sheets | [Character Lab](development/character_lab.md) |
| Trace a map, script, record or engine rule | [Research workflows](user_guide/research_workflows.md) |
| Look up a format or behavior | [Formats and behavior index](formats/README.md) |
| Assess evidence or find unanswered questions | [Research evidence index](reverse_engineering/README.md) |
| Run native oracles or implement engine behavior | [Development and contracts index](development/README.md) |
| Find a specific tool, tab or Python module | [Toolkit reference](reference/toolkit_reference.md) |
| Continue development or update the handoff | [Handoff and update rules](development/handoff.md) |

## Browse by collection

- **[User guides](user_guide/README.md)** explain practical workbench tasks.
- **[Formats and behavior](formats/README.md)** group specifications by graphics,
  world/field, battle/progression, menus, saves, text and audio.
- **[Research evidence](reverse_engineering/README.md)** links discoveries,
  assumptions, open questions, confidence ratings and investigations.
- **[Development](development/README.md)** groups conversion studies, map and
  tileset tools, native oracles, conformance contracts and maintenance notes.
- **[Architecture](architecture/README.md)** explains project roles and bundle
  specifications, with a dated capability history.
- **[Reports](../reports/README.md)** collects dated audits and measurements;
  some referenced generated artifacts are not distributed with the repository.
- **[Credits](reference/credits.md)** records the research foundations and tools.

## Read current specifications alongside dated evidence

Format documents and executable models describe the current interpretation;
dated investigations and release notes describe their recorded corpus and point
in time. Historical counts are not a promise about a newer release or a missing
chapter. Confidence labels describe the evidence's scope, and implementation or
successful decoding alone does not establish full game compatibility.

Follow native-function citations, source hashes, test fixtures and reproducible
commands. Start with [how to follow evidence](user_guide/research_workflows.md#following-evidence)
and the [testing guide](development/testing_strategy.md). A later confirmed
correction should update the relevant specification while retaining the original
audit's date and context.

All command examples run from the repository root containing `ffd_toolkit.py`.
Older references to `Python/` name that directory, rather than a required checkout
name. Optional sibling `Android/`, `Mobile/` and engine folders are research-layout
conventions; configure your own files using the [path guide](user_guide/resources_and_paths.md).
