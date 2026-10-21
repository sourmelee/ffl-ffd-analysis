"""Small deterministic descriptors and indexed, explicitly approximate retrieval."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path

import numpy as np

from .fingerprints import normalized_rgba

DESCRIPTOR_VERSION = "local-boundary-alpha-luminance-16-v1"


@dataclass(frozen=True)
class Descriptor:
    alpha: bytes
    luminance: bytes
    boundaries: int
    shape_signature: int
    visual_signature: int
    contrast: int

    @property
    def boundary_informative(self):
        return 8 <= self.boundaries.bit_count() <= 432

    def summary(self):
        return {"boundary_count": self.boundaries.bit_count(),
                "boundary_informative": self.boundary_informative, "luminance_contrast": self.contrast,
                "shape_signature": f"{self.shape_signature:016x}",
                "visual_signature": f"{self.visual_signature:016x}"}


def _bits(values):
    return int.from_bytes(np.packbits(np.asarray(values).reshape(-1)).tobytes(), "big")


def describe(image):
    if image.size != (16, 16):
        raise ValueError("Fuzzy descriptors require an explicitly normalized 16x16 cell")
    rgba = normalized_rgba(image)
    wide = rgba.astype(np.int32)
    raw = ((wide[:, :, 0]*77 + wide[:, :, 1]*150 + wide[:, :, 2]*29) >> 8)
    raw = raw * wide[:, :, 3] // 255
    contrast = int(raw.max() - raw.min())
    luminance = ((raw-raw.min())*255//contrast if contrast else np.zeros((16, 16), dtype=np.int32))
    horizontal = np.any(rgba[:, 1:] != rgba[:, :-1], axis=2)
    vertical = np.any(rgba[1:] != rgba[:-1], axis=2)
    boundary = np.concatenate((horizontal.reshape(-1), vertical.reshape(-1)))
    grid = np.zeros((16, 16), dtype=bool)
    grid[:, :-1] |= horizontal
    grid[:-1] |= vertical
    shape = grid.reshape(8, 2, 8, 2).any(axis=(1, 3))
    small = luminance.reshape(8, 2, 8, 2).sum(axis=(1, 3))
    visual = small*64 > small.sum()
    return Descriptor(rgba[:, :, 3].tobytes(), luminance.astype(np.uint8).tobytes(),
                      _bits(boundary), _bits(shape), _bits(visual), contrast)


def similarity(a, b):
    """Scores are deterministic similarities, never historical probabilities."""
    count = a.boundaries.bit_count()+b.boundaries.bit_count()
    boundary = 2*(a.boundaries & b.boundaries).bit_count()/count if count else 0.0
    alpha = 1-float(np.abs(np.frombuffer(a.alpha, dtype=np.uint8).astype(np.int16)
                         -np.frombuffer(b.alpha, dtype=np.uint8)).mean())/255
    x = np.frombuffer(a.luminance, dtype=np.uint8).astype(np.int16).reshape(16, 16)
    y = np.frombuffer(b.luminance, dtype=np.uint8).astype(np.int16).reshape(16, 16)
    luminance = 1-float(np.abs(x-y).mean())/255
    gx = np.concatenate((np.abs(np.diff(x, axis=0)).reshape(-1), np.abs(np.diff(x, axis=1)).reshape(-1)))
    gy = np.concatenate((np.abs(np.diff(y, axis=0)).reshape(-1), np.abs(np.diff(y, axis=1)).reshape(-1)))
    gradient = 1-float(np.abs(gx-gy).mean())/255
    structure = a.boundary_informative and b.boundary_informative
    shape_score = .85*boundary+.15*alpha if structure else 0.0
    visual_score = .55*luminance+.30*gradient+.15*alpha if a.contrast and b.contrast else 0.0
    return {"score": round(max(shape_score, visual_score), 6),
        "boundary_similarity": round(boundary, 6), "alpha_similarity": round(alpha, 6),
        "luminance_similarity": round(luminance, 6), "gradient_similarity": round(gradient, 6),
        "shape_score": round(shape_score, 6), "visual_score": round(visual_score, 6),
        "boundary_informative": structure,
        "route": "local_colour_boundaries" if shape_score >= visual_score else "luminance_edges"}


class CandidateIndex:
    """Eight 8-bit bands per signature; broad postings are skipped, never sliced."""
    def __init__(self, descriptors):
        self.descriptors = descriptors
        self.postings = defaultdict(set)
        for key, desc in sorted(descriptors.items()):
            for kind, signature in self._signatures(desc):
                for band in range(8):
                    self.postings[kind, band, (signature >> (8*band)) & 255].add(key)

    @staticmethod
    def _signatures(desc):
        if desc.boundary_informative:
            yield "shape", desc.shape_signature
        if desc.contrast:
            yield "visual", desc.visual_signature

    def query(self, desc, radius=7, max_bucket=256):
        if type(radius) is not int or not 0 <= radius <= 7 or type(max_bucket) is not int or max_bucket < 1:
            raise ValueError("Signature radius must be 0..7; posting limit must be positive")
        found, overflows = set(), []
        for kind, signature in self._signatures(desc):
            for band in range(8):
                posting = self.postings.get((kind, band, (signature >> (8*band)) & 255), ())
                if len(posting) > max_bucket:
                    overflows.append({"kind": kind, "band": band, "posting_size": len(posting)})
                else:
                    found.update(posting)
        filtered = []
        for key in sorted(found):
            other = self.descriptors[key]
            shape = (desc.boundary_informative and other.boundary_informative
                     and (desc.shape_signature ^ other.shape_signature).bit_count() <= radius)
            visual = desc.contrast and other.contrast and (desc.visual_signature ^ other.visual_signature).bit_count() <= radius
            if shape or visual:
                filtered.append(key)
        return filtered, {"signature_candidates": len(found), "radius_candidates": len(filtered),
            "overflow_buckets": len(overflows), "overflow_postings": overflows,
            "retrieval": "approximate", "broad_postings_skipped": bool(overflows)}


class DescriptorCache:
    """One disposable content-addressed feature table, separate from native hashes."""
    def __init__(self, directory=None):
        self.path = Path(directory)/"fuzzy-descriptors-v1.json" if directory else None
        self.entries, self.dirty = {}, False
        if self.path and self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                encoded = json.dumps(data["entries"], sort_keys=True, separators=(",", ":")).encode()
                if (isinstance(data["entries"], dict) and data["version"] == DESCRIPTOR_VERSION
                        and hashlib.sha256(encoded).hexdigest() == data["sha256"]):
                    self.entries = data["entries"]
            except (KeyError, TypeError, ValueError, OSError):
                pass

    def get(self, key, image):
        try:
            row = self.entries[key]
            alpha, luminance = bytes.fromhex(row["alpha"]), bytes.fromhex(row["luminance"])
            boundary, shape, visual = (int(row[k], 16) for k in ("boundaries", "shape", "visual"))
            contrast = row["contrast"]
            if (len(alpha) != 256 or len(luminance) != 256 or type(contrast) is not int or not 0 <= contrast <= 255
                    or not 0 <= boundary < 2**480 or not 0 <= shape < 2**64 or not 0 <= visual < 2**64):
                raise ValueError("Invalid disposable descriptor")
            return Descriptor(alpha, luminance, boundary, shape, visual, contrast)
        except (KeyError, TypeError, ValueError):
            desc = describe(image)
            self.entries[key] = {"alpha": desc.alpha.hex(), "luminance": desc.luminance.hex(),
                "boundaries": f"{desc.boundaries:0120x}", "shape": f"{desc.shape_signature:016x}",
                "visual": f"{desc.visual_signature:016x}", "contrast": desc.contrast}
            self.dirty = True
            return desc

    def flush(self):
        if not self.path or not self.dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        encoded = json.dumps(self.entries, sort_keys=True, separators=(",", ":")).encode()
        data = {"version": DESCRIPTOR_VERSION, "entries": self.entries, "sha256": hashlib.sha256(encoded).hexdigest()}
        temporary = self.path.with_suffix(f".{os.getpid()}.tmp")
        try:
            temporary.write_text(json.dumps(data, sort_keys=True, separators=(",", ":")), encoding="utf-8")
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)
