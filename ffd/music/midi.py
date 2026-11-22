"""Extract MFi melodies and run MLD Player's MIDI exporter in a single batch."""

from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass
from itertools import count
from pathlib import Path, PureWindowsPath
from zipfile import BadZipFile, ZipFile

_BRIDGE = Path(__file__).resolve().parents[2] / "tools" / "mld_midi" / "MldMidiBatch.java"
_PLAYER_CLASSES = {"container/MldParser.class", "bridge/midi/MidiBridgeExporter.class"}


@dataclass(frozen=True)
class MldTrack:
    source: str
    name: str
    data: bytes


@dataclass(frozen=True)
class MldExportResult:
    folder: Path
    extracted: int
    converted: int
    failed: int
    report: Path | None


def is_mld_player_jar(path: Path) -> bool:
    """Recognize the converter, as opposed to a game JAR or unrelated MIDI tool."""
    try:
        with ZipFile(path) as archive:
            return _PLAYER_CLASSES.issubset(archive.namelist())
    except (OSError, BadZipFile):
        return False


def _new_export_folder(destination: Path) -> Path:
    for number in count(1):
        folder = destination / ("mld-midi" if number == 1 else f"mld-midi-{number}")
        try:
            folder.mkdir()
        except FileExistsError:
            continue
        return folder


def _track_stem(name: str) -> str:
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name[:-4])[:120].rstrip(". ") or "track"
    return f"_{stem}" if PureWindowsPath(stem).is_reserved() else stem


def _convert(java: str, jar: Path, paths: list[Path], folder: Path) -> tuple[dict[int, str], str]:
    with tempfile.TemporaryDirectory(prefix=".mld-work-", dir=folder) as scratch:
        manifest = Path(scratch) / "inputs.txt"
        manifest.write_text("\n".join(str(path.resolve()) for path in paths), encoding="utf-8")
        result = subprocess.run(
            [java, "-Dfile.encoding=UTF-8", "-Djava.awt.headless=true", "--class-path",
             str(jar.resolve()), str(_BRIDGE), str(manifest), scratch],
            capture_output=True, encoding="utf-8", errors="replace", timeout=300,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    errors = {}
    for line in result.stdout.splitlines():
        index, separator, detail = line.partition("\t")
        if separator and index.isdecimal():
            errors[int(index)] = detail
    batch_error = ""
    if result.returncode:
        batch_error = result.stderr.strip() or f"Java exited with code {result.returncode}."
    return errors, batch_error


def export_mld_batch(tracks: list[MldTrack], destination: Path, java: str,
                     jar: Path) -> MldExportResult:
    """Write exact MLDs and a matching full MIDI for each convertible track."""
    folder = _new_export_folder(destination.resolve())
    paths = []
    failures = []
    used_names = set()
    for track in tracks:
        stem = _track_stem(track.name)
        path = folder / track.source / f"{stem}.mld"
        index = 2
        while str(path).casefold() in used_names:
            path = path.with_name(f"{stem}_{index}.mld")
            index += 1
        used_names.add(str(path).casefold())
        try:
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(track.data)
            paths.append(path)
        except OSError as exc:
            failures.append(f"{path.relative_to(folder)}: could not write MLD ({exc})")

    errors, batch_error = {}, ""
    if paths:
        try:
            errors, batch_error = _convert(java, jar, paths, folder)
        except (OSError, subprocess.TimeoutExpired) as exc:
            batch_error = str(exc)
    converted = 0
    for index, path in enumerate(paths):
        if path.with_suffix(".mid").is_file():
            converted += 1
        else:
            reason = errors.get(index) or ("Converter stopped" if batch_error else "No MIDI output")
            failures.append(f"{path.relative_to(folder)}: {reason}")

    report = None
    if failures or batch_error:
        report = folder / "conversion-errors.txt"
        report.write_text("\n".join(filter(None, [batch_error, *failures])) + "\n", encoding="utf-8")
    return MldExportResult(folder, len(paths), converted, len(failures), report)
