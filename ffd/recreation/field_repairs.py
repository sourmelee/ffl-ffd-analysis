"""Disabled character correction recipes using original Android and Mobile inputs."""
from hashlib import sha256

import numpy as np
from PIL import Image, ImageOps

from ..animation.parser import parse_field_anm
from ..mobile import field_chara
from ..mobile.maps import map_bytes, parse_map
from ..mobile.tables import parse_pack_directory
from ..ports.character_recolor import apply_mapping
from ..ports.model import target_stem
from .derive import quantise
from .field_effects import _donor, _double


def _check(blob, expected, label):
    if not blob or sha256(blob).hexdigest() != expected:
        raise ValueError(f"Missing or changed {label}")


def _crop(image, rect):
    x, y, w, h = rect
    if not (0 <= x < x + w <= image.width and 0 <= y < y + h <= image.height):
        raise ValueError(f"Out-of-bounds field sprite {rect}")
    return image.crop((x, y, x + w, y + h))


def _mobile_rects(files, record):
    section = field_chara.anim_section(files["boot_data.dat"])
    return [sprite[:4] for sprite in field_chara.parse_record(section, record).sprites]


def _android_rects(animation, record):
    # The parser exposes the stored row first, while image operations use x first.
    frames = parse_field_anm(animation)[record]["frames"]
    if any(f["tex_id"] != 0 for f in frames):
        raise ValueError("Expected a single field texture")
    return [(f["y"], f["x"], f["w"], f["h"]) for f in frames]


def _fit(image, original, rect, cell):
    """Match the visible Android bounds, including any padding in the native frame."""
    box = _crop(original, rect).getbbox()
    src = cell.getbbox()
    if not box or not src:
        raise ValueError(f"Missing art for {rect}")
    left, top, right, bottom = box
    tile = cell.crop(src).resize((right - left, bottom - top), Image.Resampling.NEAREST)
    image.paste(tile, (rect[0] + left, rect[1] + top))


def _props(original, donor, files, frames, options):
    output = Image.new("RGBA", original.size)
    record = options.get("mobile_record")
    source = _mobile_rects(files, record) if record is not None else options["cells"]
    # Record 24 reuses the same arrow rectangle in four different poses.
    unique = list(dict.fromkeys(frames))
    for dest, action in zip(unique, options["placements"], strict=True):
        if action == "retain":
            output.paste(_crop(original, dest), dest[:2])
            continue
        index = action["index"]
        if not 0 <= index < len(source):
            raise ValueError(f"Invalid Mobile sprite index {index}")
        cell = _crop(donor, source[index])
        if "crop" in action:
            cell = _crop(cell, action["crop"])
        if action.get("mirror"):
            cell = ImageOps.mirror(cell)
        if action.get("rotate"):
            cell = cell.transpose(Image.Transpose.ROTATE_90)
        if action.get("fade"):
            cell.putalpha(cell.getchannel("A").point(lambda a: a // 2))
        _fit(output, original, dest, cell)
    return output


def _ship(files, tiles, spec):
    """Reassemble the bow from map tiles, omitting the adjacent pairs of side posts."""
    raw = map_bytes(files, 1500, parse_pack_directory(files["boot_data.dat"]))
    _check(raw, spec["map_sha256"], "Chapter 1 map 1500")
    deck = parse_map(raw)
    if (deck["w"], deck["h"], deck["tilesets"][0], deck["palettes"][0]) != (15, 27, 10, 0):
        raise ValueError("Unexpected ship map layout")
    image = Image.new("RGBA", (240, 272))
    for layer in deck["layers"]:
        for i, word in enumerate(layer or ()):
            row, col = divmod(i, 15)
            if not (0 < word < 256 and row >= 10):
                continue
            if row < 18 and col in (1, 13):
                continue
            cell = _crop(tiles, (word % 16 * 16, word // 16 * 16, 16, 16))
            image.alpha_composite(cell, (col*16, (row-10)*16))
    # The upper posts also extend into the next tile column. Remove the
    # two remaining slivers without cutting the rail beside them.
    for x in (0, 206):
        image.paste((0, 0, 0, 0), (x, 0, x+34, 128))
    canvas = Image.new("RGBA", (512, 512))
    # Keep the deck at integer scale. Fit the narrowing prow below the
    # forward railing into the remaining height of Android record 56.
    canvas.paste(_double(image.crop((0, 0, 240, 176))), (8, 8))
    prow = image.crop((0, 176, 240, 272)).resize((240, 76), Image.Resampling.NEAREST)
    canvas.paste(_double(prow), (8, 360))
    return canvas


def _elgo(costume, face):
    """The two raised profiles share their source. Keep hat, robe and fallen pose."""
    sheet = Image.new("RGBA", (80, 144))
    profile = _crop(costume, (64, 72, 16, 24))
    # Transfer the eye, cheek and silver sideburn under the brim.
    profile.paste(_crop(face, (4, 56, 5, 3)), (4, 12))
    for x in (0, 64):
        sheet.paste(profile, (x, 72))
    sheet.paste(_crop(costume, (0, 96, 16, 48)), (0, 96))
    return sheet


def _style_cell(original, palette, face, index):
    # Keep Android pose timing and silhouette. Work at handset resolution with
    # a shared indexed ramp, then restore the native two-pixel grid.
    small = original.resize((original.width // 2, original.height // 2), Image.Resampling.BOX)
    pixels = np.array(small)
    mask = pixels[:, :, 3] >= 128
    pixels[~mask] = 0
    pixels[mask, 3] = 255
    pixels = quantise(pixels, palette)
    # A one-pixel contour keeps the outline legible through the walk cycle.
    edge = np.pad(mask, 1)
    inside = edge[1:-1, :-2] & edge[1:-1, 2:] & edge[:-2, 1:-1] & edge[2:, 1:-1]
    pixels[mask & ~inside, :3] = (16, 16, 16)
    if face and index in (0, 1, 2, 6, 7, 8, 11, 12):
        front = index < 3
        patch = face["front" if front else "side"]
        x, y, w, h, dx, dy = patch
        if not (0 <= dx <= small.width - w and 0 <= dy <= small.height - h):
            raise ValueError("Face patch outside pose")
        area = pixels[dy:dy+h, dx:dx+w]
        src = np.asarray(_crop(face["sprite"], (x, y, w, h)))
        take = (src[:, :, 3] > 0) & (area[:, :, 3] > 0)
        area[take] = src[take]
    return Image.fromarray(pixels)


def _party(original, donor, files, frames, options, lower=None):
    out = Image.new("RGBA", original.size)
    transfer = options.get("transfer") or options.get("elgo")
    if transfer:
        source = _mobile_rects(files, 1)
        if len(source) != len(frames):
            raise ValueError("Different Mobile and Android pose counts")
    face = dict(options["face"], sprite=donor) if options.get("face") else None
    for i, rect in enumerate(frames):
        android = _crop(original, rect)
        if not android.getbbox():
            continue
        if transfer:
            cell = _crop(donor, source[i])
            if not cell.getbbox():
                raise ValueError(f"Missing pose {i}")
            if lower is not None and i != 10:
                # Hair and trousers share indices on several NPCs.
                split = options["waist"]
                bottom = _crop(_crop(lower, source[i]), (0, split, cell.width, cell.height - split))
                cell.paste(bottom, (0, split))
            if "headgear" in options and i != 10:
                small = _style_cell(android, options["headgear"], None, i)
                end = 12 if 3 <= i <= 5 else 8
                cell.paste(small.crop((4, 0, 20, end)), (0, 0))
        else:
            cell = _style_cell(android, options["palette"], face, i)
        tile = _double(cell)
        x, y, w, h = rect
        if tile.width > w or tile.height > h:
            raise ValueError(f"Oversize pose {i}")
        out.paste(tile, (x + (w - tile.width)//2, y + h - tile.height))
    return out


def render_repair(item, sources, base, stem):
    """Replay one review candidate. Keep changes isolated from the approved path."""
    s, opts = item.source, item.options
    if (item.kind != "character" or item.target.get("mode") != "replace"
            or stem != target_stem(item) or stem != s["repair_target"]):
        raise ValueError("Unexpected field correction target")
    _check(base.original_raw(stem), s["android_sha256"], stem)
    animation = base.original_raw("field_anm")
    _check(animation, s["animation_sha256"], "Android field records")
    slot = s["slot"]
    files = sources.files(slot)
    _check(files.get("boot_data.dat"), s["boot_sha256"], "Mobile animation records")
    if s["field_repair"] == "ship-v1":
        tiles = sources.tileset(slot, s["entry"], s["palette"])
        _check(tiles.tobytes() if tiles else None, s["sheet_sha256"], "Mobile ship tiles")
        return _ship(files, tiles, s), tiles
    indexed = _donor(sources, slot, s)
    donor = (apply_mapping(indexed, opts["colors"]) if "colors" in opts else indexed).convert("RGBA")
    original = base.original_image(stem)
    record = opts.get("record")
    frames = _android_rects(animation, record) if record is not None else [(0, 0, *original.size)]
    if s["field_repair"] == "props-v1":
        return _props(original, donor, files, frames, opts), donor
    if s["field_repair"] != "party-v1":
        raise ValueError("Unknown field correction")
    if opts.get("elgo"):
        donor = _elgo(donor, _donor(sources, slot, s["face"]).convert("RGBA"))
    lower = None
    if "lower_colors" in opts:
        lower = apply_mapping(indexed, {**opts["colors"], **opts["lower_colors"]}).convert("RGBA")
    if "accent_indices" in opts:
        palette = indexed.getpalette()
        accents = [palette[3*i:3*i+3] for i in opts["accent_indices"]]
        opts = dict(opts, palette=opts["palette"] + accents)
    return _party(original, donor, files, frames, opts, lower), donor
