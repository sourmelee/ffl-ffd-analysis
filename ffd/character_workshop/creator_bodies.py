"""Original fallback body templates for a fresh FFOracle checkout."""
from dataclasses import dataclass

from PIL import Image, ImageDraw

from .body_project import CELL, KINDS, BodySheet, Pose, _png_bytes

PALETTE = (0, 0, 0, 50, 64, 82, 98, 120, 144, 144, 164, 184, 180, 198, 214, 216, 229, 239)
FIGURES = {
    "standard": (4, 3, 5),
    "slim": (3, 3, 5),
    "broad": (5, 3, 5),
    "tall": (4, 2, 4),
    "compact": (3, 5, 6),
}
FIELD_MOVES = ("idle", "step_a", "step_b", "ready", "reach")
FIELD = tuple((facing, move) for facing in ("down", "up", "left", "right") for move in FIELD_MOVES) + (
    ("down", "crouch"), ("down", "raise"), ("down", "hit"), ("down", "cast"), ("down", "celebrate"),
    ("left", "crouch"), ("left", "raise"), ("left", "hit"), ("left", "cast"), ("left", "ground"),
)
BATTLE = tuple(("left", move) for move in (
    "idle", "ready", "attack_reach", "attack_high", "celebrate", "attack_recovery", "ground",
    "hit", "cast_low", "cast_high", "cast_finish", "walk_a", "walk_middle", "walk_b",
))


@dataclass(frozen=True)
class Stance:
    lean: int = 0
    lower: int = 0
    stride: int = 0
    reach: tuple = (0, 0)
    raise_far: int = 0


STANCES = {
    "step_a": Stance(stride=2),
    "step_b": Stance(lower=1, stride=-2),
    "walk_a": Stance(stride=2),
    "walk_b": Stance(lower=1, stride=-2),
    "ready": Stance(lean=1, lower=1, reach=(1, -3)),
    "reach": Stance(lean=1, reach=(4, -4)),
    "crouch": Stance(lower=3),
    "raise": Stance(reach=(2, -10)),
    "hit": Stance(lean=-1, lower=2, reach=(0, -3)),
    "cast": Stance(reach=(3, -6), raise_far=4),
    "celebrate": Stance(reach=(2, -10), raise_far=8),
    "attack_reach": Stance(lean=2, lower=2, stride=2, reach=(4, -5)),
    "attack_high": Stance(lean=1, reach=(2, -11)),
    "attack_recovery": Stance(lean=1, lower=2, reach=(3, -2)),
    "cast_low": Stance(lower=2, reach=(3, -3)),
    "cast_high": Stance(reach=(2, -9)),
    "cast_finish": Stance(lean=1, reach=(4, -5)),
}


def _ground(draw, crown, head):
    y = 16 + (crown - 3) // 2
    neck = 6, y + 2
    draw.line((5, y + 2, 11, y + 3, 14, y + 4), fill=1, width=5)
    draw.line((5, y + 2, 11, y + 3, 13, y + 4), fill=3, width=3)
    draw.rounded_rectangle((1, y - 1, 6, y + min(4, head - 1)), 2, fill=4, outline=1)
    draw.point((2, y + 1), fill=2)
    return {"head_top": (4, y - 1), "neck": neck, "waist": (10, y + 3), "back": (8, y + 3),
            "shoulder_near": neck, "shoulder_far": (7, y + 2), "foot_near": (14, y + 3),
            "foot_far": (13, y + 5), "hand_near": (8, y + 5), "hand_far": None, "ground": (8, y + 5)}


def _standing(draw, figure, facing, move):
    width, crown, head = figure
    stance = STANCES.get(move, Stance())
    front = -1 if facing == "left" else 1
    profile = facing in ("left", "right")
    x = 7 + front*stance.lean
    y = crown + stance.lower
    shoulder = y + head + 1
    waist = min(18, shoulder + 5)
    half = width - 1 if profile else width
    shoulders = ((x-half, shoulder), (x+half, shoulder))
    near, far = shoulders if front == -1 or not profile else shoulders[::-1]
    feet = ((8-2-front*stance.stride, 21), (8+2+front*stance.stride, 22))
    hands = ((max(1, min(14, near[0]+front*(1+stance.reach[0]))), min(21, max(2, waist+stance.reach[1]))),
             (far[0]-front, min(21, waist-stance.raise_far)))
    for foot in feet:
        for color, thickness in ((1, 4), (3, 2)):
            draw.line((x, waist, *foot), fill=color, width=thickness)
        draw.line((foot[0], foot[1], foot[0]+front, foot[1]), fill=1)
    for start, end in zip((near, far), hands):
        draw.line((*start, *end), fill=1, width=4)
        draw.line((*start, *end), fill=3, width=2)
        draw.point(end, fill=4)
    draw.polygon(((x-half, shoulder), (x+half, shoulder), (x+half-1, waist+1),
                  (x-half+1, waist+1)), fill=3, outline=1)
    draw.line((x-1, shoulder+1, x-1, waist-1), fill=4)
    draw.rounded_rectangle((x-3, y, x+3, y+head), 2, fill=4, outline=1)
    draw.line((x-2, y+head-1, x+2, y+head-1), fill=3)
    draw.point((x-1, y+1), fill=5)
    return {"head_top": (x, y), "neck": (x, shoulder), "waist": (x, waist), "back": (x, shoulder+2),
            "shoulder_near": near, "shoulder_far": far, "foot_near": feet[0], "foot_far": feet[1],
            "hand_near": hands[0], "hand_far": hands[1], "ground": (8, 22)}


def _sheet(kind, figure, moves):
    cols, rows = KINDS[kind]
    size = cols*CELL[0], rows*CELL[1]
    sheet = Image.new("P", size)
    sheet.putpalette(PALETTE)
    sheet.info["transparency"] = 0
    poses = []
    for i, (facing, move) in enumerate(moves):
        cell = Image.new("P", CELL)
        draw = ImageDraw.Draw(cell)
        if move == "ground":
            anchors = _ground(draw, *figure[1:])
        else:
            anchors = _standing(draw, figure, facing, move)
        px, py = i % cols * CELL[0], i // cols * CELL[1]
        sheet.paste(cell, (px, py))
        poses.append(Pose((px, py, px+CELL[0], py+CELL[1]), facing, move, anchors))
    return BodySheet(kind, size, (cols, rows), tuple(poses), _png_bytes(sheet))


def starter_templates():
    return {name: {"field": _sheet("field", figure, FIELD), "battle": _sheet("battle", figure, BATTLE)}
            for name, figure in FIGURES.items()}
