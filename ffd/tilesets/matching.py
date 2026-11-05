"""Effective CPK/MC bindings shared by interactive and batch consumers.

Statistical records are candidates, not confirmed artwork identities. No input
dictionary is mutated. Palette-specific manual answers override chapter answers;
both suppress the statistical answer for the same source occurrence.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import math


def chapter_key(value):
    return str(value).replace(" ", "")


def source_chapter(paths, slot):
    """Use the loaded file's identity for statistics; retain slot aliases too."""
    from pathlib import Path
    filename = (paths or {}).get(slot)
    return Path(filename).stem if filename else chapter_key(slot)


def loaded_mapping_tables(table, overrides, slots, paths):
    """Join filename/GUI aliases before applying manual precedence, without writes.

    Otherwise a Prologue manual answer and ChapterOnline statistic could survive
    as two allegedly different sources even when the same SP occupies that slot.
    """
    from copy import deepcopy
    aliases = {}
    for slot, files in (slots or {}).items():
        if files:
            actual = source_chapter(paths, slot)
            for label in (slot, actual):
                aliases[chapter_key(label).casefold()] = actual

    def canonical(collection):
        result = {}
        labels = sorted(collection or {}, key=lambda label: (
            chapter_key(label) == aliases.get(chapter_key(label).casefold()), str(label)))
        for label in labels:
            entries = collection[label]
            if not isinstance(entries, dict):
                continue
            chapter = aliases.get(chapter_key(label).casefold(), chapter_key(label))
            dest = result.setdefault(chapter, {})
            for entry, record in entries.items():
                if not isinstance(record, dict):
                    continue
                old = dest.get(entry, {})
                merged = {**old, **deepcopy(record)}
                if isinstance(old.get("by_palette"), dict) and isinstance(record.get("by_palette"), dict):
                    merged["by_palette"] = {**old["by_palette"], **deepcopy(record["by_palette"])}
                dest[entry] = merged
        return result

    return canonical(table), {"entries": canonical((overrides or {}).get("entries", {}))}


def _record(table, chapter, entry):
    if not isinstance(table, dict) or chapter is None:
        return {}
    keys = dict.fromkeys([chapter, chapter_key(chapter)] + sorted(
        k for k in table if chapter_key(k) == chapter_key(chapter)))
    for key in keys:
        entries = table.get(key)
        if isinstance(entries, dict) and isinstance(entries.get(str(entry)), dict):
            return entries[str(entry)]
    return {}


def _target(record):
    try:
        mc, variant = int(record["mc_id"]), int(record.get("variant", 0))
        return (mc, variant) if mc >= 0 and variant >= 0 else None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def _score(record):
    try:
        value = float(record["best_sad"])
        return value if math.isfinite(value) and value >= 0 else None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


@dataclass(frozen=True)
class TilesetBinding:
    chapter: str | None
    entry: int
    palette: int | None
    mc_id: int
    variant: int
    method: str
    sad: float | None = None
    evidence_chapter: str | None = None

    @property
    def manual(self):
        return self.method.startswith("override_")

    @property
    def rank(self):
        # Manual priority is independent of the statistical score, including 0.
        priority = 0 if self.manual else 2 if self.method == "aggregate" else 3 if self.method == "numeric_fallback" else 1
        return (priority, self.sad if self.sad is not None else math.inf,
                chapter_key(self.chapter), self.entry,
                self.palette if self.palette is not None else -1,
                self.mc_id, self.variant)


def _direct(table, overrides, chapter, entry, palette):
    manual = _record((overrides or {}).get("entries", {}), chapter, entry)
    statistical = _record(table, chapter, entry)
    for record, prefix in ((manual, "override_"), (statistical, "")):
        by_palette = record.get("by_palette") or {}
        specific = by_palette.get(str(palette)) if isinstance(by_palette, dict) else None
        for candidate, method in ((specific, prefix + "palette"),
                                  (record, prefix + "chapter")):
            target = _target(candidate)
            if target is not None:
                return TilesetBinding(chapter, entry, palette, *target, method,
                                      None if prefix else _score(candidate))
    return None


def resolve_forward(table, chapter, entry, palette=None, overrides=None):
    """Compatibility policy: direct manual/statistical, aggregate, numeric.

Aggregate/numeric answers remain explicitly tagged weak fallbacks. Aggregate
statistics never import another chapter's manual decisions implicitly.
"""
    result = _direct(table, overrides, chapter, entry, palette)
    if result is not None:
        return result
    alternatives = ([_direct(table, None, ch, entry, palette) for ch in table]
                    if isinstance(table, dict) else [])
    alternatives = [b for b in alternatives if b is not None]
    if alternatives:
        donor = min(alternatives, key=lambda b: b.rank)
        return replace(donor, chapter=chapter, method="aggregate", evidence_chapter=donor.chapter)
    return TilesetBinding(chapter, entry, palette, entry, 0, "numeric_fallback")


def effective_bindings(table, overrides=None):
    """Enumerate forward-consistent source occurrences, retaining palettes.

Legacy chapter-only rows have unknown source palette (rendered as palette 0).
For rows with explicit palettes, resolve each palette separately: a manual
answer replaces only its scope, leaving other explicit palette answers intact.
"""
    table = table if isinstance(table, dict) else {}
    manual = (overrides or {}).get("entries", {})
    manual = manual if isinstance(manual, dict) else {}
    sources = set()
    for collection in (table, manual):
        for chapter, entries in collection.items():
            if not isinstance(entries, dict):
                continue
            for key in entries:
                try:
                    entry = int(key)
                    if entry >= 0:
                        sources.add((chapter_key(chapter), entry))
                except (TypeError, ValueError):
                    continue
    result = []
    for chapter, entry in sorted(sources):
        # Alias lookup must work even if an external caller supplied spaced keys.
        labels = [ch for collection in (manual, table) for ch in collection
                  if chapter_key(ch) == chapter]
        label = chapter if chapter in labels else labels[0]
        palettes = set()
        for collection in (table, manual):
            rec = _record(collection, label, entry)
            for key in (rec.get("by_palette") or {}):
                try:
                    palette = int(key)
                    if palette >= 0:
                        palettes.add(palette)
                except (TypeError, ValueError):
                    continue
        if palettes:
            palettes.add(0)  # a chapter answer also covers the native base palette
        else:
            palettes.add(None)
        for palette in sorted(palettes, key=lambda x: -1 if x is None else x):
            b = _direct(table, overrides, label, entry, palette)
            if b is not None:
                result.append(b)
    return sorted(result, key=lambda b: b.rank)


def reverse_candidates(bindings, mc_id, variant=0):
    """Exact target, variant 0, then other variants; no numeric identities."""
    return sorted((b for b in bindings if b.mc_id == mc_id), key=lambda b: (
        0 if b.variant == variant else 1 if b.variant == 0 else 2, b.rank))
