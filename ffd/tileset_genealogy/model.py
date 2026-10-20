"""Evidence records. Content identity is deliberately separate from history."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class Provenance(str, Enum):
    GENUINE_TARGET_CHAPTER = "GENUINE_TARGET_CHAPTER"
    GENUINE_OTHER_MOBILE = "GENUINE_OTHER_MOBILE"
    MOBILE_GEOMETRY_REPALETTED = "MOBILE_GEOMETRY_REPALETTED"
    ANDROID_DERIVED = "ANDROID_DERIVED"
    MANUAL_RECONSTRUCTION = "MANUAL_RECONSTRUCTION"
    UNKNOWN = "UNKNOWN"


def reconstruction_grade(platform: str | None, source_chapter: str | None,
                         target_chapter: str, *, repaletted=False,
                         manual=False) -> Provenance:
    """Grade an eventual donor operation, not the historical original asset."""
    if manual:
        return Provenance.MANUAL_RECONSTRUCTION
    if platform == "android":
        return Provenance.ANDROID_DERIVED
    if platform != "mobile" or source_chapter is None:
        return Provenance.UNKNOWN
    if repaletted:
        return Provenance.MOBILE_GEOMETRY_REPALETTED
    return (Provenance.GENUINE_TARGET_CHAPTER if source_chapter == target_chapter
            else Provenance.GENUINE_OTHER_MOBILE)


@dataclass
class Sheet:
    id: str
    platform: str
    source: str
    width: int
    height: int
    cell_width: int
    cell_height: int
    chapter: str | None = None
    slot: str | None = None
    pack: int | None = None
    entry: int | None = None
    palette: int | None = None
    mc_id: int | None = None
    variant: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def columns(self):
        return self.width // self.cell_width


@dataclass
class TileOccurrence:
    id: str
    sheet_id: str
    cell: int
    column: int
    row: int
    exact: str
    informative: bool
    transparent: bool
    topology: str | None = None
    alpha: str | None = None
    color_count: int = 0


@dataclass
class Corpus:
    sheets: list[Sheet] = field(default_factory=list)
    tiles: list[TileOccurrence] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    chapters: list[dict] = field(default_factory=list)
    maps: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    manual_evidence: dict = field(default_factory=dict)
    # Runtime-only images support optional visual review; never serialized.
    images: dict = field(default_factory=dict, repr=False)
    # First-seen RGBA colours correspond to canonical topology labels. They
    # validate cross-tile palette consistency without bloating JSON occurrences.
    topology_colors: dict = field(default_factory=dict, repr=False)
    # Optional verified map models, kept separate from legacy header inventory.
    map_data: dict = field(default_factory=dict, repr=False)


def record(value):
    return asdict(value)
