"""Semantic mask proposals from same-pose character and outfit contrasts."""
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
import re
import struct

import numpy as np
from PIL import Image

from ..characters.parser import parse_chara_set_android, parse_chara_set_mobile
from ..jobs.parser import parse_jobs_android, parse_jobs_mobile
from .core import SCHEMA, digest, fingerprints, regions
from .inventory import decode_member, load_source

METHOD = "same-native-sprite-character-job-contrast/1"
ANNOTATIONS = {
    "character": ("complete",),
    "outfit": ("complete", "detail"),
    "anatomy": ("body", "head", "face", "arms", "legs"),
    "hair": ("front", "rear", "detail"),
    "clothing": ("torso", "sleeves", "gloves", "trousers", "skirt", "footwear"),
    "armor": ("body", "headgear", "gauntlets"),
    "accessory": ("belt", "jewelry", "detail"),
    "overlay": ("cape", "wing", "tail", "effect"),
    "equipment": ("weapon", "shield"),
    "identity": ("detail",),
}


@dataclass(frozen=True)
class Sample:
    asset: dict
    frame: dict
    character: int
    job: int
    cut: int
    pixels: Image.Image
    pose: tuple
    evidence: tuple

    @cached_property
    def reference(self):
        return {"source": self.asset["provenance"], "member_id": self.character,
                "job_id": self.job, "cut": self.cut, "frame_rect": self.frame["rect"],
                "frame_sha256": self.frame["fingerprints"]["exact"], "pose": list(self.pose),
                "layout_member_sha256": dict(self.evidence)}


def _outfits(files, platform):
    mobile = platform == "mobile"
    chars = (parse_chara_set_mobile if mobile else parse_chara_set_android)(files["chara_set.dat"])
    jobs = (parse_jobs_mobile if mobile else parse_jobs_android)(files["boot_data.dat"])
    for member in chars:
        cut = member["f173"]
        if member["job"] != 1 or cut not in (0, 1):
            continue
        for job in jobs:
            body = job["body"]
            offset = 1+2*cut
            if len(body) > offset+1 and body[offset]:
                yield (body[offset], member["f190"]), (member["id"], job["id"], cut, body[offset+1])


def _sheet_key(asset):
    prov = asset["provenance"]
    if prov["platform"] == "mobile":
        return prov["entry"], prov["palette"]
    match = re.fullmatch(r"fldchr(\d+)_(\d+)\.(?:png|dat)", prov["member"])
    return tuple(map(int, match.groups())) if match else None


def _samples(assets, files, source_hash, platform, job_limit=None):
    bank = "btlanm.dat" if platform == "mobile" else "btlanm_sp.dat"
    evidence = tuple((name, digest(files[name])) for name in ("chara_set.dat", "boot_data.dat", bank))
    sheets = {}
    for asset in assets:
        key = _sheet_key(asset)
        if key is not None and asset["provenance"]["source_sha256"] == source_hash:
            # A source containing DAT and decoded PNG aliases supplies only one sample.
            sheets.setdefault(key, asset)
    images = {}
    for key, (character, job, cut, record) in _outfits(files, platform):
        if key not in sheets or (job_limit is not None and job not in job_limit):
            continue
        asset = sheets[key]
        prov = asset["provenance"]
        for frame in asset["layout"]["frames"]:
            refs = [ref for ref in frame.get("native_refs", [])
                    if ref["member"] == bank and ref["record"] == record]
            if not refs:
                continue
            if key not in images:
                blob = files[prov["member"]]
                if digest(blob) != prov["member_sha256"]:
                    raise ValueError(f"{prov['member']}: member changed since the census")
                images[key] = decode_member(blob, prov).convert("RGBA")
            pixels = images[key].crop(tuple(frame["rect"]))
            if fingerprints(pixels)["exact"] != frame["fingerprints"]["exact"]:
                raise ValueError(f"{prov['member']}: frame changed since the census")
            for ref in refs:
                yield Sample(asset, frame, character, job, cut, pixels,
                             (bank, record, ref["sprite"]), evidence)


def _different_frames(base, others, dimension):
    seen = {base.frame["fingerprints"]["exact"]}
    rows = []
    for other in others:
        key = other.frame["fingerprints"]["exact"]
        if other.pixels.size == dimension and key not in seen:
            rows.append(other)
            seen.add(key)
    return rows


def _propose(sample, stable, contrasting, role, min_pixels):
    base = np.asarray(sample.pixels)
    visible = base[:, :, 3] != 0
    stable = stable[:64]
    same = np.zeros(visible.shape, dtype=np.uint16)
    witness = np.zeros(visible.shape, dtype=np.uint64)
    for index, other in enumerate(stable):
        equal = (np.asarray(other.pixels) == base).all(axis=2)
        same += equal
        witness[equal] |= np.uint64(1) << np.uint64(index)
    # Contrasts must actually draw here, so transparent gaps cannot imply change.
    difference = np.zeros(visible.shape, dtype=np.uint16)
    for other in contrasting:
        comparison = np.asarray(other.pixels)
        difference += (comparison[:, :, 3] != 0) & (comparison != base).any(axis=2)
    minimum_agreement = 2 if role == "identity" else len(stable)
    selection = visible & (same >= minimum_agreement) & (difference >= 2)
    reference = sample.reference
    # Split by witness set, so every retained pixel has the same positive
    # corroborating appearances even when many jobs obscure different details.
    for pattern in np.unique(witness[selection]):
        mask_array = selection & (witness == pattern)
        if np.count_nonzero(mask_array) < min_pixels:
            continue
        selected = Image.fromarray(np.where(mask_array[:, :, None], base, 0).astype(np.uint8))
        support = [other.reference for index, other in enumerate(stable) if int(pattern) & (1 << index)]
        for mask in regions(selected):
            if mask["pixel_count"] < min_pixels:
                continue
            component = Image.new("RGBA", selected.size)
            for y, x, length in mask["mask_runs"]:
                component.paste(sample.pixels.crop((x, y, x+length, y+1)), (x, y))
            yield {"method": METHOD, "role": role, "subtype": "detail", "reference": reference,
                   "native_size": list(sample.pixels.size), "mask": mask,
                   "fingerprints": fingerprints(component.crop(tuple(mask["bounds"]))),
                   "support": support, "contrast": [row.reference for row in contrasting],
                   "pixel_origin": "original_visible"}


def contrasts(samples, min_pixels=3):
    """Compare native coordinates only within one source, pose, cut and size."""
    groups = defaultdict(list)
    for sample in samples:
        scope = sample.asset["provenance"]["source_sha256"]
        groups[scope, sample.pose, sample.cut, sample.pixels.size].append(sample)
    for group in groups.values():
        actors, jobs = defaultdict(list), defaultdict(list)
        group.sort(key=lambda s: (s.character, s.job, s.frame["fingerprints"]["exact"], s.asset["id"]))
        for sample in group:
            actors[sample.character].append(sample)
            jobs[sample.job].append(sample)
        for sample in group:
            # Uniform model/palette copies and repeated renders are not independent.
            same_actor = [row for row in actors[sample.character] if row.job != sample.job]
            same_job = [row for row in jobs[sample.job] if row.character != sample.character]
            actor_contrast = _different_frames(sample, same_actor, sample.pixels.size)
            job_contrast = _different_frames(sample, same_job, sample.pixels.size)
            if len(actor_contrast) < 2 or len(job_contrast) < 2:
                continue
            minimum = min_pixels*4 if sample.asset["provenance"]["platform"] == "android" else min_pixels
            yield from _propose(sample, actor_contrast, job_contrast, "identity", minimum)
            yield from _propose(sample, job_contrast, actor_contrast, "outfit", minimum)


def analyze(census, *, source_names=(), read_source=load_source, job_limit=None):
    if census.get("schema") != SCHEMA:
        raise ValueError("Choose a Character Workshop census")
    scopes, warnings, components, stats = defaultdict(list), [], [], []
    for asset in census["assets"]:
        prov = asset["provenance"]
        if (prov["namespace"] == "original" and prov["platform"] in ("android", "mobile")
                and (not source_names or Path(prov["source"]).name in source_names)):
            scopes[prov["platform"], prov["source"]].append(asset)
    for (platform, path), assets in sorted(scopes.items()):
        try:
            files, hash_value, _ = read_source(Path(path), platform)
            if any(row["provenance"]["source_sha256"] != hash_value for row in assets):
                raise ValueError("Source changed since the census")
            samples = list(_samples(assets, files, hash_value, platform, job_limit))
            found = list(contrasts(samples))
            stats.append({"path": path, "platform": platform, "samples": len(samples),
                          "proposals": len(found)})
            components.extend(found)
        except (ValueError, KeyError, TypeError, IndexError, OSError, struct.error) as exc:
            warnings.append({"source": path, "message": str(exc)})
    return components, stats, warnings
