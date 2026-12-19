"""Select map excerpts and read their native chip animation for tileset review."""

from collections import defaultdict
from functools import lru_cache
import struct

import numpy as np

from ..field.chips import CONST_SPEED, ChipWorld, current_frame, load_chip_attribute


def sheet_name(ref):
    return f"mc{ref['mc_id']}_{ref['variant']}"


class ChipAnimations:
    def __init__(self, capk, constants):
        self.capk = capk
        self.constants = constants

    @lru_cache(maxsize=256)
    def world(self, mc):
        if not self.capk:
            return None
        world = ChipWorld(1, 1, [], const=self.constants)
        try:
            load_chip_attribute(world, self.capk, 0, mc)
        except (IndexError, ValueError, struct.error):
            return None
        return world

    @lru_cache(maxsize=32768)
    def sequence(self, mc, tile):
        """Return native ticks per step and ordered cell IDs for one cycle."""
        world = self.world(mc)
        if world is None or tile >= world.tinfo[0][3]:
            return 0, (tile,)
        rec = world.records[0][tile]
        _, _, _, animated, mode, frames, speed, *_ = rec
        hold = world.const_byte(CONST_SPEED + speed)
        if not animated or mode not in (0, 1) or frames < 2:
            return 0, (tile,)
        if not hold or tile + frames > 256:
            return 0, (tile,)
        steps = frames if mode == 0 else 2 * (frames - 1)
        sequence = []
        for i in range(steps):
            world.frame = hold * i
            sequence.append(current_frame(world, rec))
        return hold, tuple(sequence)

    def unavailable(self, mc, tiles):
        world = self.world(mc)
        if world is None:
            return bool(tiles)
        for tile in tiles:
            rec = world.records[0][tile]
            if tile >= world.tinfo[0][3] or (rec[3] and rec[4] in (0, 1) and rec[5] > 1
                                             and not self.sequence(mc, tile)[0]):
                return True
        return False


def window_totals(mask, width, height):
    prefix = np.pad(mask, ((1, 0), (1, 0))).cumsum(0, dtype=np.int32).cumsum(1, dtype=np.int32)
    return prefix[height:, width:] - prefix[:-height, width:] - prefix[height:, :-width] + prefix[:-height, :-width]


def indexed_maps(records):
    by_sheet = defaultdict(list)
    for record in records:
        for name in sorted({sheet_name(ref) for ref in record.slots.values()}):
            by_sheet[name].append(record)
    return by_sheet


def select_excerpts(records, stem, fallback, retained, animation):
    """Pick up to three map crops toward usage, fallback and native animation evidence."""
    best = [None, None, None]
    with_usage = with_motion = with_fallback = 0
    with_unknown_animation = 0
    for record in records:
        active = {index: ref for index, ref in record.slots.items() if sheet_name(ref) == stem}
        masks = np.zeros((3, record.height, record.width), dtype=bool)
        unknown = False
        for plane in record.layers:
            if plane is None:
                continue
            words = np.asarray(plane).reshape(record.height, record.width)
            for slot, ref in active.items():
                uses_slot = (words != 0) & (words >> 8 == slot)
                tiles = words & 255
                used = list(map(int, np.unique(tiles[uses_slot])))
                if not used:
                    continue
                unknown |= animation.unavailable(ref["mc_id"], used)
                sequences = {tile: animation.sequence(ref["mc_id"], tile)[1] for tile in used}
                masks[0] |= uses_slot
                masks[1] |= uses_slot & np.isin(tiles, [tile for tile, frames in sequences.items()
                                                       if (fallback | retained).intersection(frames)])
                masks[2] |= uses_slot & np.isin(tiles, [tile for tile, frames in sequences.items() if len(frames) > 1])
        if not masks[0].any():
            continue
        with_usage += 1
        with_fallback += bool(masks[1].any())
        with_motion += bool(masks[2].any())
        with_unknown_animation += unknown
        width, height = min(9, record.width), min(7, record.height)
        counts = [window_totals(mask, width, height) for mask in masks]
        for i, count in enumerate(counts):
            if not count.any():
                continue
            # One extra feature placement outranks any density difference in the crop.
            score = count * (width * height + 1) + counts[0]
            y, x = np.unravel_index(int(score.argmax()), score.shape)
            rank = (int(count[y, x]), int(counts[0][y, x]))
            if best[i] is None or rank > best[i][0]:
                best[i] = rank, record, (int(x), int(y), width, height)
    selected = {}
    for purpose, result in zip(("placements", "Android art", "animation"), best):
        if result is None:
            continue
        _, record, rect = result
        selected.setdefault((record.id, rect), [record, rect, []])[2].append(purpose)
    return list(selected.values()), {"bound": len(records), "used": with_usage, "animated": with_motion,
                                     "fallback": with_fallback, "animation_unknown": with_unknown_animation}


def excerpt_draws(record, rect, stem, animation, atlas_for):
    """Read the selected portion of the map in layer order for synchronized viewers."""
    x, y, width, height = rect
    atlases = {}
    for slot, ref in record.slots.items():
        name = sheet_name(ref)
        sheet = atlas_for(name)
        if sheet is None and ref["variant"] != 0:
            sheet = atlas_for(f"mc{ref['mc_id']}_0")
        atlases[slot] = (name, sheet)
    draws = []
    for layer in record.layers:
        if layer is None:
            continue
        for row in range(height):
            for col in range(width):
                slot, tile = divmod(layer[(y + row) * record.width + x + col], 256)
                if slot not in atlases or (slot == 0 and tile == 0):
                    continue
                name, atlas = atlases[slot]
                hold, frames = animation.sequence(record.slots[slot]["mc_id"], tile)
                draws.append([col + row * width, atlas, name == stem, hold, list(frames)])
    return draws
