"""Rebuild reviewed tileset art from native Mobile material at 16 px per cell."""
from __future__ import annotations

import numpy as np
from PIL import Image


def cell(sheet, tile, size=16):
    x, y = tile % 16 * size, tile // 16 * size
    return sheet.crop((x, y, x + size, y + size))


class Assembly:
    def __init__(self, sources, *, clear=False):
        self.sources = sources
        self.image = Image.new("RGBA", (256, 256)) if clear else sources[0].copy()
        self.changes = {}

    def put(self, tile, image, action, *donors):
        if isinstance(image, np.ndarray):
            image = Image.fromarray(image)
        self.image.paste(image, (tile % 16 * 16, tile // 16 * 16))
        self.changes[tile] = (action, donors)

    def copy(self, tile, source, donor):
        self.put(tile, cell(self.sources[source], donor), "Mobile cell remap", (source, donor))


def remap(assembly, reference, parameters):
    for target, donor in parameters["cells"].items():
        assembly.copy(int(target), 0, donor)


def stairs(assembly, reference, parameters):
    native = assembly.sources[0]
    floor = np.asarray(cell(native, 119))
    for tile, gains in parameters["gains"].items():
        shade = floor.copy()
        shade[:, :, :3] = np.rint(floor[:, :, :3] * np.asarray(gains)[:, None, None]).astype(np.uint8)
        assembly.put(int(tile), shade, "Shaded Mobile stair", (0, 119))
    join = np.concatenate((np.asarray(cell(native, 124))[8:], floor[8:]), axis=0)
    assembly.put(248, join, "Joined Mobile stair and floor", (0, 124), (0, 119))


def native_colors(sheet, tiles):
    pixels = np.concatenate([np.asarray(cell(sheet, t)).reshape(-1, 4) for t in tiles])
    return np.unique(pixels[pixels[:, 3] > 0, :3], axis=0)


def recolor(reference, palette):
    delta = reference[..., :3].astype(float)[..., None, :] - palette
    out = reference.copy()
    out[..., :3] = palette[np.argmin(np.sum(delta**2, axis=-1), axis=-1)]
    out[out[..., 3] == 0, :3] = 0
    return out


def trace_shape(reference, tile):
    return np.asarray(cell(reference, tile, 32).resize((16, 16), Image.Resampling.NEAREST))


def relight(assembly, reference, parameters):
    tile, donor = parameters["tile"], parameters["donor"]
    palette_tiles = parameters["palette_tiles"]
    native = assembly.sources[0]
    pixels = np.array(cell(native, donor))
    before, after = (trace_shape(reference, t)[..., :3].astype(float) for t in (donor, tile))
    # A black offset keeps lighting estimates stable at the edge of the rocks.
    gain = np.clip((after + 16) / (before + 16), .3, 2.3)
    pixels[..., :3] = np.clip(np.rint((pixels[..., :3].astype(float) + 16) * gain - 16), 0, 255)
    pixels = recolor(pixels, native_colors(native, palette_tiles))
    assembly.put(tile, pixels, "Mobile rock with fitted variant lighting",
                 *((0, t) for t in dict.fromkeys([donor, *palette_tiles])))


def ship(assembly, reference, parameters):
    native = assembly.sources[0]
    trim_tiles = (67, 68, 69, 111, 209, 210)
    step_tiles = (63, 79, 98)
    rails = native_colors(native, trim_tiles)
    steps = native_colors(native, step_tiles)
    y, x = np.indices((16, 16))
    trim_donors = tuple((0, t) for t in trim_tiles)
    step_donors = tuple((0, t) for t in step_tiles)
    trim_layout = parameters.get("stair_plate") == "trim"
    for tile in (228, 229, 243, 244, 245):
        ref = trace_shape(reference, tile)
        trim = recolor(ref, rails)
        if tile == 243:
            assembly.put(tile, trim, "Mobile trim on traced railing", *trim_donors)
            continue
        upper = tile in (228, 229)
        left = tile in (228, 244)
        wall = (x >= 6) & (x < 10)
        inner = x >= 10 if left else x < 6
        floor = 57 if upper and trim_layout else 66
        patch = np.array(cell(native, floor))
        tread = inner & (y >= 6) if upper else inner & (y < 5)
        structure = wall & (y >= 4) if upper else wall | (inner & (y >= 5))
        patch[tread] = recolor(ref, steps)[tread]
        patch[structure] = trim[structure]
        assembly.put(tile, patch, "Traced railing and steps on Mobile deck",
                     (0, floor), *trim_donors, *step_donors)

    if "stair_plate" in parameters:
        assembly.copy(241, 0, 73 if trim_layout else 66)
        return
    for tile in (225, 241):
        assembly.copy(tile, 1, 17)

    fittings = parameters.get("fittings")
    if fittings:
        for tile, source in fittings.items():
            if int(tile) != 222:
                assembly.copy(int(tile), 2, source)
        donor = assembly.sources[2]
        palette_tiles = parameters["cap_palette"]
        cap = recolor(trace_shape(reference, 222), native_colors(donor, palette_tiles))
        barrel, rows = parameters["barrel_join"]
        cap[-rows:] = np.asarray(cell(donor, barrel))[-rows:]
        assembly.put(222, cap, "Traced cannon cap with Mobile barrel join", *((2, t) for t in palette_tiles))


def linked_ship(assembly, reference, parameters):
    # Start from the approved ship material and place only verified cells in
    # the related atlas. Its unrecovered cells must stay transparent.
    ship_material, ship_changes = assembly.image, assembly.changes
    assembly.image = Image.new("RGBA", (256, 256))
    assembly.changes = {}
    same = [(tile, -1, tile) for tile in parameters["same_ship_cells"]]
    for target, source, donor in (*same, *parameters["relocated_cells"]):
        if source == -1:
            action, donors = ship_changes.get(donor, ("Mobile ship cell", ((0, donor),)))
            assembly.put(target, cell(ship_material, donor), action, *donors)
        else:
            assembly.copy(target, source, donor)

    if parameters.get("traced_cells"):
        samples = parameters["trace_palette"]
        palette = np.unique(np.concatenate([native_colors(assembly.sources[i], tiles) for i, tiles in samples]), axis=0)
        donors = tuple((i, t) for i, tiles in samples for t in tiles)
        for target in parameters["traced_cells"]:
            pixels = recolor(trace_shape(reference, target), palette)
            assembly.put(target, pixels, "Traced ship fitting with Mobile trim colors", *donors)

    lip = parameters.get("native_lip")
    if lip:
        deck = np.asarray(cell(assembly.sources[0], 35))
        for target, donor in lip.items():
            piece = np.array(cell(assembly.sources[2], donor))
            if int(target) == 202:
                # Preserve the ladder stiles where they rise into the wood.
                piece[:3] = deck[:3]
                piece[3:9, 4:12] = deck[3:9, 4:12]
            else:
                piece[:10] = deck[:10]
            assembly.put(int(target), piece, "Mobile ladder and platform lip with native deck grain",
                         (2, donor), (0, 35))

    if parameters.get("match_top_gold"):
        _match_top_gold(assembly)


def _match_top_gold(assembly):
    def gold(pixels):
        red = pixels[..., 0]
        return (pixels[..., 3] > 0) & (red >= 110) & (red.astype(int) - pixels[..., 2] > 25)

    left, bracket = (np.asarray(cell(assembly.image, t)) for t in (56, 72))
    ramp = np.unique(np.vstack((left[gold(left), :3], bracket[gold(bracket), :3])), axis=0)
    dark = ramp[np.argmin(ramp.astype(float).sum(axis=1))]
    beam_colors = (left[1, 3, :3], left[1, 4, :3], dark)
    for tile in (198, 199, 200):
        pixels = np.array(cell(assembly.image, tile))
        trim = gold(pixels)
        delta = pixels[trim, :3].astype(float)[:, None, :] - ramp
        pixels[trim, :3] = ramp[np.argmin(np.sum(delta**2, axis=-1), axis=1)]
        for y, rgb in enumerate(beam_colors):
            pixels[y, trim[y] & (pixels[y, :, 0] >= 180), :3] = rgb
        if tile == 198:
            # Carry the Mobile left rail's highlight down through the corner.
            strip = pixels[10:, 2:6, :3]
            visible = pixels[10:, 2:6, 3] > 0
            strip[visible] = np.broadcast_to(left[0, 2:6, :3], strip.shape)[visible]
        _, donors = assembly.changes[tile]
        assembly.put(tile, pixels, "Traced top rail matched to Mobile left rail gold", *donors, (0, 56), (0, 72))


def sepia(assembly, reference, parameters):
    native = [np.asarray(sheet) for sheet in assembly.sources]
    out = native[0].copy()
    visible = out[:, :, 3] > 0
    signatures = np.concatenate([image[visible, :3] for image in native], axis=1)
    keys, inverse = np.unique(signatures, axis=0, return_inverse=True)
    lut = {tuple(signature): rgb for signature, rgb in parameters["colors"]}
    out[visible, :3] = np.array([lut[tuple(key)] for key in keys], dtype=np.uint8)[inverse.reshape(-1)]
    assembly.image = Image.fromarray(out)


def rift(assembly, reference, parameters):
    for tile in parameters["tiles"]:
        pixels = np.asarray(cell(assembly.sources[0], tile))
        revised = pixels.copy()
        for src, dst in parameters["foliage"]:
            matches = np.all(pixels[:, :, :3] == src, axis=-1) & (pixels[:, :, 3] > 0)
            revised[matches, :3] = dst
        assembly.put(tile, revised, "Mobile terrain with Rift foliage colors", (0, tile), (1, 60), (1, 61))


def _cycle(sheet, base, size):
    return np.stack([np.asarray(cell(sheet, base + phase, size)) for phase in range(3)])


def _fit_mask(rgb, light, dark):
    spread = dark - light
    energy = np.sum(spread[:2]**2, axis=(0, 3))
    numerator = np.sum((rgb[:2] - light[:2]) * spread[:2], axis=(0, 3))
    mix = np.clip(np.divide(numerator, energy, out=np.zeros_like(numerator), where=energy > 0), 0, 1)
    return mix, np.abs(light + spread * mix[None, :, :, None] - rgb)


def _mobile_grid(array):
    return array.reshape(16, 2, 16, 2).mean(axis=(1, 3))


def _shade(light, dark, mask, levels):
    weight = np.rint(mask * (levels - 1)) / (levels - 1)
    return np.rint(light + (dark - light) * weight[None, :, :, None]).astype(np.uint8)


def water(assembly, reference, parameters):
    assembly.copy(15, 1, 36)
    native = assembly.sources[0]
    open_water, dark_water, corner, bank = 76, 215, 124, 51
    shadows = dict.fromkeys((121, 215, 218, 221, 228, 231, 234, 237, 244, 247, 250), open_water)
    shadows[105] = 54
    if parameters.get("connected_shade"):
        shadows[48] = open_water
    for base, donor, still in ((0, 0, True), (16, 16, True), (89, 12, False),
                              (92, 28, False), (108, 25, False)):
        for phase in range(3):
            assembly.copy(base + phase, 0, donor if still else donor + phase)

    def android_rgb(base):
        return _cycle(reference, base, 32)[..., :3].astype(float)

    wave_ref, dark_ref = android_rgb(open_water), android_rgb(dark_water)
    slopes = np.array([np.polyfit(wave_ref[:2, :, :, c].ravel(), dark_ref[:2, :, :, c].ravel(), 1)[0]
                       for c in range(3)])
    ratio = dark_ref[:2].mean(axis=(0, 1, 2)) / wave_ref[:2].mean(axis=(0, 1, 2))
    wave = _cycle(native, open_water, 16)
    colors = wave[..., :3].astype(float)
    center = colors.mean(axis=(0, 1, 2))
    dark = np.clip(center * ratio + (colors - center) * slopes, 0, 255)

    masks = {base: _mobile_grid(_fit_mask(android_rgb(base), android_rgb(donor), dark_ref)[0])
             for base, donor in shadows.items()}
    corner_ref = android_rgb(corner)
    bank_mix, bank_error = _fit_mask(corner_ref, android_rgb(bank), dark_ref)
    wave_mix, wave_error = _fit_mask(corner_ref, wave_ref, dark_ref)
    use_wave = _mobile_grid(wave_error[:2].mean(axis=(0, 3)) < bank_error[:2].mean(axis=(0, 3))) > 0.5
    masks[corner] = np.where(use_wave, _mobile_grid(wave_mix), _mobile_grid(bank_mix))
    corner_light = _cycle(native, bank, 16)
    corner_light[:, use_wave] = wave[:, use_wave]

    # Use a single shade ladder so the ICP color limit and joins hold across phases.
    original = assembly.image.copy()
    for levels in range(16, 1, -1):
        assembly.image = original.copy()
        for target, mask in masks.items():
            light_base = bank if target == corner else shadows[target]
            pixels = corner_light.copy() if target == corner else _cycle(native, light_base, 16)
            light = pixels[..., :3].astype(float)
            pixels[..., :3] = _shade(light, dark, mask, levels)
            for phase, frame in enumerate(pixels):
                donors = tuple((0, t + phase) for t in sorted({light_base, open_water}))
                assembly.put(target + phase, frame, "Mobile water with fitted shadow", *donors)
        if assembly.image.getcolors(256) is not None:
            return
    raise ValueError("Reconstructed water cannot fit the retail ICP palette")


OPERATIONS = {"remap": remap, "stairs": stairs, "water": water, "ship": ship, "linked_ship": linked_ship,
              "sepia": sepia, "rift": rift, "relight": relight}
