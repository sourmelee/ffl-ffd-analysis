# Getting started

[Documentation home](../README.md) · [User guides](README.md) · [Files and paths](resources_and_paths.md)

## Install and launch

Python **3.11 and 3.12** were used for the current checks. The full workbench
requires **Tkinter**, **Pillow** (including `PIL.ImageTk`) and **NumPy**. Headless
parsers can be imported without opening a Tk window; individual tools may need
additional packages or original game files.

Open a terminal in the repository root, the folder containing `ffd_toolkit.py`.
Older documents call this folder `Python/`; a standalone checkout can have any
name and location.

```sh
python -m venv .venv
```

Activate the environment with `.venv\Scripts\Activate.ps1` in PowerShell, or
`source .venv/bin/activate` in a POSIX shell. Then:

```sh
python -m pip install Pillow numpy
python ffd_toolkit.py
```

If you prefer to skip activation, run `.venv\Scripts\python.exe` on Windows or
`.venv/bin/python` elsewhere in place of `python` in these commands.

## Load the first source

1. Open **Project → Files**. The **File** menu also provides the loading commands.
2. Load an Android `.obb`, or choose **Load folder as Android assets
   (.obb-equivalent)** for a folder containing extracted assets. Select the folder
   containing files such as `boot_data.dat`, rather than its parent directory.
3. For Mobile research, load each `.sp` into its matching chapter slot. Chapters
   can carry different versions of an asset with the same numeric ID.
4. Open **Graphics → Characters**,
   **World → Maps**, or **Game data → Data Browser**, and choose the view's
   platform/source controls. A source that lacks
   the needed file can produce an empty view without indicating a broken install.
5. Save a `.ffdproj` using the **File** menu to reopen the same sources later.

An `.apk` supplies APK resources, not the complete OBB asset collection. A Mobile
`.jar` and `.jam` supply application resources and metadata; most chapter data
comes from `.sp` scratchpads. See the [input table](resources_and_paths.md#which-files-do-i-need).

## Configure optional analysis tools

Open **Tools → Tool Runner → Your files** to set the native library, extracted
OBB folder, Mobile JAR and Java executable where needed. Loading an archive into
Files and configuring a command-line tool's input are separate operations.

ARM oracles need `unicorn` and `pyelftools`, plus a compatible **ARM64**
`libjniproxy.so`. Mobile JVM oracles need a **JDK 11+**, including `javac`, and the
original Mobile JAR. These are optional for ordinary asset browsing. Follow the
[ARM](../development/arm_oracle.md) or [JVM](../development/jvm_oracle.md) guide
before interpreting oracle results.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| `python` is unavailable | Use the installed interpreter's command, such as `py` or `python3`, consistently for both installation and launch. |
| `No module named PIL` or `numpy` | Install dependencies with the same interpreter used to launch FFOracle. |
| Tkinter or ImageTk is unavailable | Run `python -m tkinter`; install your distribution's Tk/ImageTk support if this fails. |
| A view is empty | Check platform selection, loaded source type, chapter slot and whether that source contains the required file. |
| An analyzer cannot find game data | Configure **Your files**, pass the tool's explicit input options, or use its documented environment variables. |
| A reopened project has missing sources | Restore the relative folder layout or reload the moved inputs; consult [project portability](resources_and_paths.md#projects-and-sharing). |
| Browsing appears stale after changing a source | Reload that source. For graphics, use **Clear caches** and select the asset again. |
| A live-oracle test skips | Check its optional packages, file paths and opt-in variables in the [testing guide](../development/testing_strategy.md). |

To report a problem, include the FFOracle version, Python/OS versions, the view or
command, platform, source hash or source description, record ID and full error.
Review logs and screenshots for local paths before publishing them.
