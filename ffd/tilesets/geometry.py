"""Explicit shared layout corrections; never infer a rule from a matching ID alone."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
from pathlib import Path

from PIL import Image

from .recipe_materials import cell

RETAINED_ANDROID = "Android layout art retained"

@lru_cache(maxsize=1)
def geometry_rules():
    path = Path(__file__).resolve().parents[2] / "data/tileset_geometry_rules.json"
    return json.loads(path.read_text(encoding="utf-8"))["rules"]


def shared_cells(spec, donors):
    """Resolve declared geometry before explicit cell edits, retaining donor colors.

    Source/reference image hashes are checked by render_layout. A rule is opt-in
    per layout and restricted to its reviewed target family. Explicit edits win.
    """
    cells, actions = {}, {}
    for declaration in spec.get("geometry_rules", ()):
        name, source = declaration["rule"], declaration["source"]
        if name not in geometry_rules():
            raise ValueError(f"Unknown shared tileset geometry rule: {name}")
        rule = geometry_rules()[name]
        target = spec.get("target")
        if not target or target[0] not in rule["target_mc_ids"]:
            raise ValueError(f"{name} is not reviewed for this target family")
        if source not in donors:
            raise ValueError(f"{name} requires its declared Mobile donor")
        for destination, source_tile in rule["cells"].items():
            binding = [source, source_tile]
            if destination in cells and cells[destination] != binding:
                raise ValueError(f"Conflicting shared geometry at tile {destination}")
            cells[destination] = binding
            actions[int(destination)] = f"Shared Mobile geometry: {name}"
        for tile in rule.get("retain_android_cells", ()):
            destination = str(tile)
            binding = [None, None]
            if destination in cells and cells[destination] != binding:
                raise ValueError(f"Conflicting shared geometry at tile {tile}")
            cells[destination] = binding
            actions[tile] = RETAINED_ANDROID
    cells.update(spec.get("cells", {}))
    for destination in spec.get("cells", {}):
        actions.pop(int(destination), None)
    return cells, actions


def verified_geometry(source, android, mc_id, variant):
    """Identify an automatic geometry rule from the actual source and target art."""
    if android is None or android.size != (512, 512) or source.size != (256, 256):
        return None
    for name, rule in geometry_rules().items():
        verification = rule.get("automatic", {})
        expected = verification.get("targets", {}).get(f"{mc_id}_{variant}")
        if expected is None or hashlib.sha256(android.convert("RGBA").tobytes()).hexdigest() != expected:
            continue
        from ..tileset_genealogy.fingerprints import fingerprint
        if all(fingerprint(cell(source, int(tile)))["topology"] in hashes
               for tile, hashes in verification["source_topologies"].items()):
            return name, rule
    return None


def copy_verified_mobile_cells(output, source, geometry, *, overrides=(), trace=None, identity=None):
    """Copy whole Mobile donor cells without removing art from their original slots."""
    name, rule = geometry
    for destination, donor in rule["cells"].items():
        target = int(destination)
        dc, dr = target % 16, target // 16
        if f"{dc},{dr}" in overrides:
            continue
        art = cell(source, donor).resize((32, 32), Image.Resampling.NEAREST)
        output.paste(art, (dc * 32, dr * 32))
        if trace is not None:
            trace.recipe_cell((dc, dr), f"Shared Mobile geometry: {name}",
                              [(source, (donor % 16, donor // 16), identity or trace.source)])


def retain_verified_android_cells(output, android, geometry, trace=None):
    for tile in geometry[1].get("retain_android_cells", ()):
        dc, dr = tile % 16, tile // 16
        output.paste(cell(android, tile, 32), (dc * 32, dr * 32))
        if trace is not None:
            trace.android((dc, dr), android, RETAINED_ANDROID)
