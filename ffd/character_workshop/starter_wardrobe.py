"""Original pixel-art starter wardrobe for the custom body authoring grids."""
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageDraw

from .body_project import CELL
from .core import identity

SOURCE = "Original Workshop wardrobe"
REVISION = "starter-art/1"
SKINS = {
    "Mannequin": (),
    "Clay": ("#573241", "#945e58", "#bd836e", "#d9a389", "#f0c6a9"),
    "Amber": ("#4e302a", "#8b573b", "#af7547", "#d59b60", "#f3c282"),
    "Umber": ("#352d3b", "#604352", "#875e61", "#ab7a67", "#ca9b7d"),
}
COLORS = {
    "Ink": ("#202038", "#37355b", "#5f5782", "#9d83aa"),
    "Copper": ("#4a2637", "#97473b", "#cc6948", "#f69967"),
    "Silver": ("#33465a", "#637d91", "#a9c1cb", "#e7f2ef"),
    "Moss": ("#263d42", "#4b6950", "#78a35c", "#b9d681"),
    "Lagoon": ("#213950", "#316f7c", "#3baca5", "#9ce3ce"),
    "Mulberry": ("#382744", "#6a3d62", "#ad6285", "#ef9aa8"),
    "Ocean": ("#21334e", "#3a5984", "#618db4", "#add5d9"),
    "Sand": ("#4d383d", "#86674e", "#b69061", "#e6c691"),
    "Coal": ("#252937", "#3b4554", "#656c75", "#a2aab0"),
    "Saffron": ("#4c3239", "#a4643f", "#da9c46", "#ffe29a"),
}


@dataclass(frozen=True)
class Item:
    key: str
    name: str
    category: str
    style: str
    slots: tuple
    variants: tuple
    outfit: str
    layer: str

    @property
    def revision(self):
        return identity([REVISION, vars(self), {name: COLORS[name] for name in self.variants}])


ITEMS = (
    Item("scout-windcut", "Wind-swept Fringe", "Hair", "sweep", ("front_hair",), ("Copper", "Ink", "Silver"), "Trail Scout", "Front hair"),
    Item("courier-crop", "Short Harbor Crop", "Hair", "crop", ("front_hair",), ("Ink", "Silver", "Copper"), "Harbor Courier", "Front hair"),
    Item("keeper-curls", "Market Day Curls", "Hair", "curls", ("front_hair",), ("Silver", "Copper", "Ink"), "Juniper Market Keeper", "Front hair"),
    Item("keeper-braid", "Long Tied Braid", "Hair", "braid", ("rear_hair",), ("Silver", "Copper", "Ink"), "Juniper Market Keeper", "Rear hair"),
    Item("courier-tail", "Low Sailor's Tie", "Hair", "tail", ("rear_hair",), ("Ink", "Copper", "Silver"), "Harbor Courier", "Rear hair"),
    Item("scout-freckles", "Trail Freckles", "Face", "freckles", ("face",), ("Copper", "Ink"), "Trail Scout", "Clothing"),
    Item("courier-brows", "Steady Brows", "Face", "brows", ("face",), ("Ink", "Copper"), "Harbor Courier", "Clothing"),
    Item("keeper-smile", "Warm Shopkeeper's Smile", "Face", "smile", ("face",), ("Copper", "Coal"), "Juniper Market Keeper", "Clothing"),
    Item("warden-beard", "Trim Pointed Beard", "Face", "beard", ("face",), ("Silver", "Ink", "Copper"), "Garden Warden", "Clothing"),
    Item("scout-vest", "Trail Scout Vest", "Tops", "vest", ("upper",), ("Moss", "Sand", "Lagoon"), "Trail Scout", "Clothing"),
    Item("courier-jacket", "Harbor Short Jacket", "Tops", "jacket", ("upper",), ("Lagoon", "Ocean", "Mulberry"), "Harbor Courier", "Clothing"),
    Item("keeper-apron", "Striped Market Tunic", "Tops", "tunic", ("upper",), ("Saffron", "Mulberry", "Moss"), "Juniper Market Keeper", "Clothing"),
    Item("warden-plate", "Copper Garden Armor", "Tops", "armor", ("upper",), ("Copper", "Silver", "Coal"), "Garden Warden", "Clothing"),
    Item("scout-breeches", "Trail Riding Breeches", "Bottoms", "breeches", ("lower",), ("Sand", "Coal", "Moss"), "Trail Scout", "Clothing"),
    Item("courier-trousers", "Harbor Straight Trousers", "Bottoms", "trousers", ("lower",), ("Ocean", "Coal", "Mulberry"), "Harbor Courier", "Clothing"),
    Item("keeper-skirt", "Juniper Pleated Skirt", "Bottoms", "skirt", ("lower",), ("Mulberry", "Sand", "Moss"), "Juniper Market Keeper", "Clothing"),
    Item("keeper-robe", "Festival Wrap Robe", "Outfits", "robe", ("upper", "lower"), ("Mulberry", "Lagoon", "Saffron"), "Juniper Market Keeper", "Clothing"),
    Item("warden-coat", "Gardener's Long Coat", "Outfits", "coat", ("upper", "lower"), ("Moss", "Coal", "Copper"), "Garden Warden", "Clothing"),
    Item("scout-boots", "Ridge Hiking Boots", "Footwear", "boots", ("feet",), ("Sand", "Coal", "Copper"), "Trail Scout", "Clothing"),
    Item("courier-shoes", "Dockworker Deck Shoes", "Footwear", "shoes", ("feet",), ("Ocean", "Sand", "Coal"), "Harbor Courier", "Clothing"),
    Item("keeper-sandals", "Juniper Strap Sandals", "Footwear", "sandals", ("feet",), ("Sand", "Copper", "Coal"), "Juniper Market Keeper", "Clothing"),
    Item("courier-cap", "Harbor Visor Cap", "Headgear", "cap", ("headgear",), ("Ocean", "Lagoon", "Sand"), "Harbor Courier", "Front accessories"),
    Item("warden-circlet", "Copper Leaf Circlet", "Headgear", "circlet", ("headgear",), ("Copper", "Silver", "Saffron"), "Garden Warden", "Front accessories"),
    Item("scout-belt", "Scout's Double Buckle", "Accessories", "belt", ("belt",), ("Sand", "Coal", "Copper"), "Trail Scout", "Front accessories"),
    Item("courier-scarf", "Knot-Tied Harbor Scarf", "Accessories", "scarf", ("front_accessory",), ("Mulberry", "Lagoon", "Saffron"), "Harbor Courier", "Front accessories"),
    Item("keeper-bag", "Juniper Satchel", "Accessories", "bag", ("rear_accessory",), ("Sand", "Copper", "Moss"), "Juniper Market Keeper", "Rear accessories"),
    Item("warden-cape", "Garden Rain Cape", "Accessories", "cape", ("rear_accessory",), ("Moss", "Ocean", "Mulberry"), "Garden Warden", "Rear accessories"),
)
INVENTORY = {item.key: item for item in ITEMS}
PRESETS = {
    "Trail Scout": ("scout-windcut", "scout-freckles", "scout-vest", "scout-breeches", "scout-boots", "scout-belt"),
    "Harbor Courier": ("courier-crop", "courier-tail", "courier-brows", "courier-jacket",
                       "courier-trousers", "courier-shoes", "courier-cap", "courier-scarf"),
    "Juniper Market Keeper": ("keeper-curls", "keeper-braid", "keeper-smile", "keeper-robe",
                              "keeper-sandals", "keeper-bag"),
    "Garden Warden": ("scout-windcut", "warden-beard", "warden-coat", "scout-boots",
                      "warden-circlet", "warden-cape"),
}


def search(category=None, query="", outfit=None):
    terms = query.casefold().split()
    return [item for item in ITEMS
            if (not category or item.category == category) and (not outfit or item.outfit == outfit)
            and all(term in f"{item.name} {item.category} {item.outfit} {' '.join(item.variants)}".casefold()
                    for term in terms)]


def _head(draw, style, anchors, facing, c):
    x, y = anchors["head_top"]
    edge, dark, lit, gleam = c
    side = facing in ("left", "right")
    if style in ("sweep", "crop", "curls"):
        outline = [(x-3, y+1), (x-2, y-1), (x+2, y-1), (x+3, y), (x+3, y+3),
                   (x+1, y+2), (x-2, y+3), (x-3, y+3)]
        draw.polygon(outline, fill=edge)
        draw.line((x-2, y, x+2, y), fill=lit, width=2)
        if style == "sweep":
            draw.polygon([(x-3,y+1),(x+2,y),(x,y+3),(x-2,y+2),(x-3,y+4)], fill=dark)
            draw.line((x-2,y+1,x+1,y), fill=gleam)
        elif style == "crop":
            draw.line((x-3,y+2,x+3,y+2), fill=dark)
            draw.point((x-2,y),fill=gleam)
        else:
            for dx, dy in ((-3, 0), (-1, -1), (1, 0), (3, 1), (-3, 3)):
                draw.rectangle((x+dx-1, y+dy, x+dx, y+dy+1), fill=lit)
                draw.point((x+dx, y+dy), fill=gleam)
        if facing == "up":
            draw.rectangle((x-2,y+2,x+2,y+5), fill=dark)
            draw.line((x-1,y+2,x+1,y+3), fill=lit)
        elif side:
            far = x+2 if facing == "left" else x-2
            draw.line((far,y+1,far,y+4), fill=dark)
    elif style in ("braid", "tail"):
        dx = 2 if facing == "left" else -2 if facing == "right" else 0
        end = y+(11 if style == "braid" else 9)
        draw.line((x+dx,y+2,x+dx*2,y+7,x+dx*2-1,end), fill=edge, width=4)
        draw.line((x+dx,y+2,x+dx*2,y+7,x+dx*2-1,end), fill=lit, width=2)
        draw.line((x+dx*2-1,end-2,x+dx*2,end-2), fill=gleam)
    elif style in ("cap", "circlet"):
        if style == "cap":
            draw.rounded_rectangle((x-3,y-1,x+3,y+2), radius=1, fill=edge)
            draw.line((x-2,y,x+2,y), fill=lit, width=2)
            brim = -1 if facing == "left" else 1 if facing == "right" else 0
            draw.line((x-3+brim,y+2,x+3+brim,y+2), fill=dark, width=2)
        else:
            draw.line((x-3,y+2,x+3,y+2), fill=edge, width=2)
            draw.line((x-2,y+2,x+2,y+2), fill=lit)
            draw.point((x,y+1), fill=gleam)
    elif facing != "up":
        shift = -1 if facing == "left" else 1 if facing == "right" else 0
        center = x+shift
        eyes = [center-1, center+1] if not side else [center]
        for eye in eyes:
            draw.point((eye,y+3), fill=edge)
        if style == "brows":
            for eye in eyes:
                draw.point((eye,y+2), fill=dark)
        elif style == "freckles":
            for cheek in (center-2,center+2) if not side else (center+1,):
                draw.point((cheek,y+4), fill=lit)
        elif style == "beard":
            draw.polygon([(center-2,y+4),(center+2,y+4),(center+1,y+6),(center,y+7),(center-1,y+6)], fill=dark)
            draw.point((center,y+6), fill=lit)
        else:
            draw.line((center-1,y+5,center+1,y+5), fill=dark)
            draw.point((center,y+4), fill=gleam)


def _garment(canvas, base, anchors, facing, style, c):
    draw = ImageDraw.Draw(canvas)
    x, waist = anchors["waist"]
    legs = min(anchors["foot_near"][1], anchors["foot_far"][1])
    shoulder = min(anchors["shoulder_near"][1], anchors["shoulder_far"][1])
    side = facing in ("left", "right")
    half = 3 if side else max(4, abs(anchors["shoulder_near"][0]-anchors["shoulder_far"][0])//2+1)
    edge, dark, lit, gleam = c
    if style in ("breeches", "trousers"):
        bottom = min(legs-2, waist+4) if style == "breeches" else legs-1
        draw.rectangle((x-5,waist,x+5,bottom), fill=dark)
        draw.line((x-1,waist+1,x-1,bottom), fill=lit)
        draw.line((x+1,waist,x+1,bottom), fill=edge)
        draw.line((x-4,waist,x+4,waist), fill=edge)
        canvas.putalpha(ImageChops.multiply(canvas.getchannel("A"), base.getchannel("A")))
    elif style == "skirt":
        draw.polygon([(x-2,waist),(x+2,waist),(x+half,legs-1),(x-half,legs-1)], fill=edge)
        draw.polygon([(x-1,waist),(x+1,waist),(x+half-1,legs-2),(x-half+1,legs-2)], fill=lit)
        draw.line((x-1,waist+1,x-2,legs-2), fill=dark)
    else:
        long = style in ("robe", "coat")
        hem = max(waist+1, legs-2) if long else waist+1
        width = half if long else max(2, half-1)
        draw.polygon([(x-half+1,shoulder-1),(x+half-1,shoulder-1),(x+half,shoulder+1),
                      (x+width,hem),(x-width,hem),(x-half,shoulder+1)], fill=edge)
        draw.polygon([(x-half+1,shoulder),(x+half-1,shoulder),(x+width-1,hem-1),
                      (x-width+1,hem-1)], fill=lit)
        for dx in (-half+2, half-2):
            draw.line((x+dx,shoulder+1,x+dx,hem-1), fill=dark)
        if style == "vest":
            draw.polygon([(x-1,shoulder),(x+1,shoulder),(x,shoulder+2)], fill=edge)
        elif style in ("jacket", "coat"):
            draw.line((x,shoulder+1,x,hem-1), fill=edge)
            for y in range(shoulder+2, hem, 2):
                draw.point((x+1,y), fill=gleam)
        elif style in ("tunic", "robe"):
            draw.line((x-2,shoulder+1,x+1,hem-1), fill=dark, width=2)
            draw.line((x-width+1,hem-1,x+width-1,hem-1), fill=gleam)
        else:
            draw.line((x-2,shoulder+2,x+2,shoulder+2), fill=gleam, width=2)
            draw.line((x-2,shoulder+4,x+2,shoulder+4), fill=dark)
        if style == "armor":
            for name in ("shoulder_near", "shoulder_far"):
                sx, sy = anchors[name]
                draw.rectangle((sx-1,sy-1,sx+1,sy+1), fill=edge)
                draw.point((sx,sy-1), fill=gleam)


def _extras(draw, anchors, facing, style, c):
    edge, dark, lit, gleam = c
    if style in ("boots", "shoes", "sandals"):
        for key in ("foot_far", "foot_near"):
            x, y = anchors[key]
            toe = -1 if facing == "left" else 1 if facing == "right" else 0
            height = 3 if style == "boots" else 1
            draw.rectangle((x-1,y-height,x+1,y), fill=edge)
            draw.line((x,y-height,x,y-1), fill=lit)
            draw.line((x+min(-1,toe*2),y,x+max(1,toe*2),y), fill=dark)
            if style == "sandals":
                draw.point((x,y), fill=gleam)
    elif style == "belt":
        x, y = anchors["waist"]
        draw.line((x-2,y,x+2,y), fill=edge, width=2)
        draw.point((x,y), fill=gleam if facing != "up" else lit)
    elif style == "scarf":
        x, y = anchors["neck"]
        draw.line((x-2,y,x+2,y), fill=lit, width=2)
        draw.line((x+1,y+1,x+2,y+4), fill=dark, width=2)
        draw.point((x-1,y), fill=gleam)
    elif style == "bag":
        x, y = anchors["back"]
        dx = 2 if facing != "right" else -2
        draw.rounded_rectangle((x+dx-2,y-1,x+dx+2,y+4),radius=1,fill=edge)
        draw.rectangle((x+dx-1,y,x+dx+1,y+3),fill=lit)
        draw.point((x+dx,y+1),fill=gleam)
    elif style == "cape":
        x, y = anchors["back"]
        width = 4 if facing in ("up", "down") else 3
        draw.polygon([(x-1,y-2),(x+1,y-2),(x+width,y+8),(x-width,y+8)], fill=edge)
        draw.polygon([(x,y-1),(x+width-1,y+7),(x-width+1,y+7)], fill=dark)
        draw.line((x,y+1,x+1,y+6), fill=lit)


def paint(item, variant, pose, base):
    """Render original art for one pose or return None for an unsupported pose."""
    arguments = pose.anchors
    style = item.style
    if variant not in item.variants:
        raise ValueError(f"{item.name} has no {variant} palette")
    if pose.motion == "ground" and item.category not in ("Hair", "Face", "Headgear"):
        return None
    required = ("head_top", "neck", "waist", "back", "shoulder_near", "shoulder_far", "foot_near", "foot_far")
    if any(arguments.get(name) is None for name in required):
        return None
    canvas = Image.new("RGBA", CELL)
    draw = ImageDraw.Draw(canvas)
    colors = COLORS[variant]
    if item.category in ("Hair", "Face", "Headgear"):
        _head(draw, style, arguments, pose.facing, colors)
    elif item.category in ("Tops", "Bottoms", "Outfits"):
        _garment(canvas, base, arguments, pose.facing, style, colors)
    else:
        _extras(draw, arguments, pose.facing, style, colors)
    return canvas
