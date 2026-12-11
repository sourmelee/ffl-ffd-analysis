"""Native party pose previews and unclipped offset measurements."""
from dataclasses import dataclass

import numpy as np
from PIL import Image

from ..mobile.anim import transform
from .core import identity, digest

MAX_OFFSET = 24
T = Image.Transpose
ANDROID_ORIENTATIONS = (None, T.FLIP_LEFT_RIGHT, T.FLIP_TOP_BOTTOM, T.ROTATE_180,
                        T.ROTATE_90, T.TRANSPOSE, T.TRANSVERSE, T.ROTATE_270)


@dataclass(frozen=True)
class Pose:
    image: Image.Image
    x: int = 0
    y: int = 0

    def fingerprint(self):
        return identity([self.x, self.y, self.image.size, digest(self.image.tobytes())])


class PoseGap(ValueError):
    """The native key cannot supply comparable pixels."""


def _crop(sheet, x, y, w, h):
    if not (0 <= x < x+w <= sheet.width and 0 <= y < y+h <= sheet.height):
        raise PoseGap("rectangle_outside_sheet")
    return sheet.crop((x, y, x+w, y+h)).convert("RGBA")


def _layers(parts):
    if not parts:
        return Pose(Image.new("RGBA", (1, 1)))
    left = min(x for x, _, _ in parts)
    top = min(y for _, y, _ in parts)
    width = max(x + part.width for x, _, part in parts) - left
    height = max(y + part.height for _, y, part in parts) - top
    if max(width, height) > 512:
        raise PoseGap("pose_too_large")
    canvas = Image.new("RGBA", (width, height))
    for x, y, part in parts:
        canvas.alpha_composite(part, (x-left, y-top))
    return Pose(canvas, left, top)


def mobile_pose(record, sheet, animation, key):
    """Compare visible pose pixels at twice the native Mobile resolution."""
    parts = []
    for part in record.anims[animation].frames[key].parts:
        if part.alpha == 0:
            continue
        if part.kind != 0:
            raise PoseGap("non_sprite_mobile_part")
        if not 0 <= part.sprite < len(record.sprites):
            raise PoseGap("invalid_mobile_sprite")
        sx, sy, w, h, slot = record.sprites[part.sprite]
        if slot != 0:
            raise PoseGap("secondary_texture_slot")
        image = transform(_crop(sheet, sx, sy, w, h), part.attr)
        if part.alpha != 255:
            image.putalpha(image.getchannel("A").point(lambda a: a * part.alpha // 255))
        parts.append((part.x, part.y, image))
    pose = _layers(parts)
    doubled = pose.image.resize((pose.image.width*2, pose.image.height*2), Image.Resampling.NEAREST)
    return Pose(doubled, pose.x*2, pose.y*2)


def android_pose(record, sheet, animation, key):
    """Render the Android key's integral slot-0 sprite parts for inspection."""
    _, first, _, _ = record.anims[animation]
    if not 0 <= first+key < len(record.keys):
        raise PoseGap("invalid_android_key")
    _, count, offset = record.keys[first+key]
    if count < 0 or (count and not 0 <= offset <= offset+count <= len(record.parts)):
        raise PoseGap("invalid_android_part_table")
    layers = []
    for sprite, x, y, _u6, _u8, orientation, color, rotation in record.parts[offset:offset+count]:
        if sprite == -1 or color[0] == 0:
            continue
        if not 0 <= sprite < len(record.sprites):
            raise PoseGap("invalid_android_sprite")
        slot, sx, sy, w, h = record.sprites[sprite]
        if slot != 0:
            raise PoseGap("secondary_texture_slot")
        if rotation % 360 or not 0 <= orientation < len(ANDROID_ORIENTATIONS):
            raise PoseGap("unsupported_android_transform")
        image = _crop(sheet, sx, sy, w, h)
        if color != b"\xff\xff\xff\xff":
            pixels = np.asarray(image).astype(np.uint16) * np.asarray(tuple(reversed(color)), dtype=np.uint16) // 255
            image = Image.fromarray(pixels.astype(np.uint8))
        op = ANDROID_ORIENTATIONS[orientation]
        if op is not None:
            image = image.transpose(op)
        layers.append((x, y, image))
    return _layers(layers)


def check_offset(dx, dy):
    if any(type(value) is not int or abs(value) > MAX_OFFSET for value in (dx, dy)):
        raise ValueError(f"Offsets must be integer pixels between {-MAX_OFFSET} and {MAX_OFFSET}")


class Comparison:
    def __init__(self, mobile, android):
        self.mobile, self.android = mobile, android
        self.a, self.b = np.asarray(mobile.image), np.asarray(android.image)
        self.ma, self.mb = self.a[:, :, 3] != 0, self.b[:, :, 3] != 0
        self.mobile_count = int(np.count_nonzero(self.ma))
        self.android_count = int(np.count_nonzero(self.mb))

    def _overlap(self, dx, dy):
        # Array slices represent the same world pixels. Original visible counts
        # stay fixed even if the offset moves the pictures out of each other.
        bx = self.android.x + dx - self.mobile.x
        by = self.android.y + dy - self.mobile.y
        left, top = max(0, bx), max(0, by)
        right, bottom = min(self.a.shape[1], bx+self.b.shape[1]), min(self.a.shape[0], by+self.b.shape[0])
        if left >= right or top >= bottom:
            return None
        return (np.s_[top:bottom, left:right], np.s_[top-by:bottom-by, left-bx:right-bx])

    def score(self, dx, dy):
        check_offset(dx, dy)
        area = self._overlap(dx, dy)
        overlap, exact = 0, 0
        if area is not None:
            a, b = area
            both = self.ma[a] & self.mb[b]
            overlap = int(both.sum())
            exact = int(np.count_nonzero(both & np.all(self.a[a] == self.b[b], axis=2)))
        return {"dx": dx, "dy": dy, "mobile_visible": self.mobile_count, "android_visible": self.android_count,
                "overlap": overlap, "exact_rgba": exact, "mobile_uncovered": self.mobile_count-overlap,
                "android_extra": self.android_count-overlap,
                "exact_pose": self.mobile_count > 0 and exact == self.mobile_count == self.android_count}

    def rank(self, radius=4, limit=3):
        check_offset(radius, 0)
        if radius < 0 or not 1 <= limit <= 10:
            raise ValueError("Choose radius 0–24 and a result limit of 1–10")
        positions = []
        for dy in range(-radius, radius+1):
            for dx in range(-radius, radius+1):
                area = self._overlap(dx, dy)
                overlap = int(np.count_nonzero(self.ma[area[0]] & self.mb[area[1]])) if area else 0
                positions.append((overlap, dx, dy))
        # Only color-score positions that can still place within the limit.
        threshold = sorted((overlap for overlap, _, _ in positions), reverse=True)[min(limit, len(positions))-1]
        candidates = [self.score(dx, dy) for overlap, dx, dy in positions if overlap >= threshold]
        return sorted(candidates, key=lambda a: (-a["overlap"], -a["exact_rgba"],
                                                  abs(a["dx"])+abs(a["dy"]), a["dy"], a["dx"]))[:limit]

    def previews(self, dx, dy):
        check_offset(dx, dy)
        m, a = self.mobile, self.android
        left, top = min(m.x, a.x+dx), min(m.y, a.y+dy)
        right = max(m.x+m.image.width, a.x+dx+a.image.width)
        bottom = max(m.y+m.image.height, a.y+dy+a.image.height)
        size = (right-left, bottom-top)
        if max(size) > 1600:
            raise PoseGap("Poses are too far apart for a shared preview")
        left_image, right_image = Image.new("RGBA", size), Image.new("RGBA", size)
        left_image.paste(m.image, (m.x-left, m.y-top))
        right_image.paste(a.image, (a.x+dx-left, a.y+dy-top))
        mp, ap = np.asarray(left_image), np.asarray(right_image)
        mm, am = mp[:, :, 3] != 0, ap[:, :, 3] != 0
        diff = np.zeros(mp.shape, dtype=np.uint8)
        diff[mm & ~am] = (235, 119, 190, 255)
        diff[am & ~mm] = (82, 205, 244, 255)
        both = mm & am
        diff[both] = (245, 196, 74, 255)
        diff[both & np.all(mp == ap, axis=2)] = (112, 221, 130, 255)
        return left_image, right_image, Image.blend(left_image, right_image, .5), Image.fromarray(diff)
