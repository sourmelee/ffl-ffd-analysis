"""Versioned deterministic RGBA fingerprints with optional content cache."""
from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

import numpy as np
from PIL import Image

from .model import Corpus, Sheet, TileOccurrence

FINGERPRINT_VERSION = "rgba-transparent-zero-topology-v2"


def normalized_rgba(image: Image.Image) -> np.ndarray:
    pixels = np.array(image.convert("RGBA"), dtype=np.uint8)
    # Hidden RGB is not visible artwork. Partially opaque RGB is preserved.
    pixels[pixels[:, :, 3] == 0, :3] = 0
    return pixels


def fingerprint(image: Image.Image) -> dict:
    pixels = normalized_rgba(image)
    header = struct.pack(">II", image.width, image.height)
    digest = hashlib.sha256(header + pixels.tobytes()).hexdigest()
    opaque = pixels[:, :, 3] != 0
    # Empty/flat filler remains in the content index but cannot seed a family.
    informative = bool(opaque.any() and np.any(pixels != pixels[0, 0]))
    # Preserve the equality partition of colours, rather than luminance ranks.
    # First-occurrence labels survive any bijective palette permutation/recolour.
    # Alpha remains exact; opaque tiles do not all collapse to one shape hash.
    _, first, inverse = np.unique(np.frombuffer(pixels.tobytes(), dtype=">u4"),
                                   return_index=True, return_inverse=True)
    order = np.argsort(first)
    labels = np.empty(len(first), dtype=np.uint32)
    labels[order] = np.arange(len(first), dtype=np.uint32)
    alpha = pixels[:, :, 3].tobytes()
    topology = hashlib.sha256(header + alpha + labels[inverse].astype(">u4").tobytes()).hexdigest()
    colors = pixels.reshape(-1, 4)[first[order]].tolist()
    return {"exact": digest, "informative": informative,
            "transparent": not bool(opaque.any()), "topology": topology,
            "alpha": hashlib.sha256(header + alpha).hexdigest(),
            "color_count": len(colors), "topology_colors": colors}


def add_sheet(corpus: Corpus, sheet: Sheet, image: Image.Image,
              cache_dir: Path | None = None, keep_image=False):
    """Split by native cell size, with no padding, rescaling, or position hash."""
    if image.size != (sheet.width, sheet.height):
        raise ValueError("Sheet dimensions do not match decoded image")
    if sheet.cell_width <= 0 or sheet.cell_height <= 0:
        raise ValueError("Cell dimensions must be positive")
    if sheet.width % sheet.cell_width or sheet.height % sheet.cell_height:
        raise ValueError("Image is not an integral cell grid; refusing silent crop")
    rgba = normalized_rgba(image)
    sheet_hash = hashlib.sha256(rgba.tobytes()).hexdigest()
    key = hashlib.sha256((FINGERPRINT_VERSION + str((image.size,
        sheet.cell_width, sheet.cell_height)) + sheet_hash).encode()).hexdigest()
    path = cache_dir / (key + ".json") if cache_dir else None
    cells = None
    expected = sheet.columns * (sheet.height // sheet.cell_height)
    if path and path.exists():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            candidate = saved["cells"]
            if (saved["key"] == key and len(candidate) == expected
                    and all(set(c) == {"exact", "informative", "transparent", "topology",
                                      "alpha", "color_count", "topology_colors"}
                            and all(isinstance(c[k], str) and len(c[k]) == 64
                                    and all(ch in "0123456789abcdef" for ch in c[k])
                                    for k in ("exact", "topology", "alpha"))
                            and type(c["informative"]) is bool
                            and type(c["transparent"]) is bool
                            and type(c["color_count"]) is int
                            and 0 < c["color_count"] <= sheet.cell_width * sheet.cell_height
                            and len(c["topology_colors"]) == c["color_count"]
                            and all(len(color) == 4 and all(type(channel) is int
                                and 0 <= channel <= 255 for channel in color)
                                for color in c["topology_colors"]) for c in candidate)):
                cells = candidate
        except (ValueError, KeyError, TypeError, OSError):
            pass  # A truncated/obsolete cache is disposable; sources are not.
    if cells is None:
        cells = [fingerprint(image.crop((x, y, x + sheet.cell_width,
                  y + sheet.cell_height)))
                 for y in range(0, sheet.height, sheet.cell_height)
                 for x in range(0, sheet.width, sheet.cell_width)]
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"key": key, "cells": cells},
                                      sort_keys=True), encoding="utf-8")
    sheet.metadata["normalized_rgba_sha256"] = sheet_hash
    sheet.metadata["cell_count"] = len(cells)
    sheet.metadata["fingerprint_version"] = FINGERPRINT_VERSION
    corpus.sheets.append(sheet)
    for cell, fp in enumerate(cells):
        fields = {k: v for k, v in fp.items() if k != "topology_colors"}
        tile_id = f"{sheet.id}/cell/{cell}"
        corpus.topology_colors[tile_id] = fp["topology_colors"]
        corpus.tiles.append(TileOccurrence(
            id=tile_id, sheet_id=sheet.id, cell=cell,
            column=cell % sheet.columns, row=cell // sheet.columns, **fields))
    if keep_image:
        corpus.images[sheet.id] = image.convert("RGBA").copy()
