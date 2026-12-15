"""Editable characters assembled from the original custom wardrobe."""
from dataclasses import dataclass, replace
from functools import lru_cache
import io
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image, ImageColor

from .body_project import (
    CELL, KINDS, MAX_MEMBER, PROJECTS, _png, _png_bytes, _read_member,
    decode_project, load_project, project_bytes, save_project_bytes,
)
from .core import digest
from . import retail_wardrobe
from .starter_wardrobe import INVENTORY, PRESETS, SKINS, SOURCE, paint

SCHEMA = "fforacle.character_workshop.character/1"
CHARACTERS = PROJECTS.with_name("characters")
def lookup_item(key):
    """Starter wardrobe item, or a retail reference item from the local library."""
    item = INVENTORY.get(key) or retail_wardrobe.lookup(key)
    if item is None:
        raise KeyError(key)
    return item


SLOT_ORDER = ("face", "rear_accessory", "rear_hair", "retail_body", "lower", "upper", "feet",
              "front_hair", "headgear", "belt", "front_accessory")


@dataclass(frozen=True)
class Equipped:
    key: str
    variant: str
    offset: tuple = (0, 0)

    @property
    def item(self):
        return lookup_item(self.key)


class Character:
    def __init__(self, body):
        self.body = body
        self.name = "Untitled character"
        self.skin = "Mannequin"
        self.equipped = ()
        self.names = {}
        self.overrides = {}
        self._undo = []
        self._redo = []
        self._art = {}
        self._skins = {}
        self._saved = self._state()

    def _state(self):
        return self.body, self.name, self.skin, self.equipped, self.names.copy(), self.overrides.copy()

    @property
    def dirty(self):
        return self._state() != self._saved

    def _restore(self, state):
        self.body, self.name, self.skin, self.equipped, self.names, self.overrides = state

    def _change(self, **updates):
        before = self._state()
        for key, value in updates.items():
            setattr(self, key, value)
        if self._state() != before:
            self._undo.append(before)
            self._undo = self._undo[-40:]
            self._redo.clear()

    def undo(self):
        if self._undo:
            self._redo.append(self._state())
            self._restore(self._undo.pop())

    def redo(self):
        if self._redo:
            self._undo.append(self._state())
            self._restore(self._redo.pop())

    def label(self, key):
        return self.names.get(key, lookup_item(key).name)

    def rename(self, name):
        self._change(name=_name(name))

    def rename_item(self, key, name):
        item = lookup_item(key)
        name = _name(name)
        names = {**self.names, key: name}
        if name == item.name:
            names.pop(key)
        self._change(names=names)

    def set_skin(self, skin):
        if skin not in SKINS:
            raise ValueError("Choose a skin palette")
        self._change(skin=skin)

    def set_body(self, body):
        self._change(body=body, overrides={})

    def equip(self, key, variant=None):
        item = lookup_item(key)
        current = next((part for part in self.equipped if part.key == key), None)
        variant = variant or (current.variant if current else item.variants[0])
        part = replace(current, variant=variant) if current else Equipped(key, variant)
        _validate_part(part)
        remaining = tuple(other for other in self.equipped if not set(item.slots).intersection(other.item.slots))
        ordered = tuple(sorted((*remaining, part), key=_slot_priority))
        self._change(equipped=ordered)

    def remove(self, key):
        self._change(equipped=tuple(part for part in self.equipped if part.key != key))

    def set_offset(self, key, x, y):
        parts = tuple(replace(part, offset=(x, y)) if part.key == key else part for part in self.equipped)
        for part in parts:
            _validate_part(part)
        self._change(equipped=parts)

    def preset(self, name):
        parts = [Equipped(key, INVENTORY[key].variants[0]) for key in PRESETS[name]]
        self._change(equipped=tuple(sorted(parts, key=_slot_priority)))

    def clear(self):
        self._change(equipped=())

    def _base(self, kind):
        key = self.body, kind, self.skin
        if key not in self._skins:
            colors = SKINS[self.skin]
            if not colors:
                return _original(self.body, kind)
            with Image.open(io.BytesIO(self.body.sheets[kind].raw)) as source:
                palette = source.getpalette()
                for index, color in enumerate(colors, 1):
                    palette[index*3:index*3+3] = ImageColor.getrgb(color)
                source.putpalette(palette)
                self._skins[key] = source.convert("RGBA")
        return self._skins[key]

    def pose_art(self, kind, part, index):
        blob = self.overrides.get((kind, part, index))
        if blob is not None:
            return _png(blob, size=CELL)
        return self._generated_art(kind, part)[0].crop(self.body.sheets[kind].poses[index].rect)

    def override_pose(self, kind, part, index, artwork):
        _validate_part(part)
        if not 0 <= index < len(self.body.sheets[kind].poses):
            raise ValueError("Invalid pose index")
        key = kind, part, index
        overrides = self.overrides.copy()
        if artwork is None:
            overrides.pop(key, None)
        else:
            if artwork.size != CELL:
                raise ValueError("Pose correction must fit the body cell")
            overrides[key] = _png_bytes(artwork.convert("RGBA"))
        self._change(overrides=overrides)

    def item_art(self, kind, part):
        drawing, missing = self._generated_art(kind, part)
        edits = {index: blob for (sheet_kind, edited, index), blob in self.overrides.items()
                 if kind == sheet_kind and part == edited}
        if edits:
            drawing = drawing.copy()
            for index, blob in edits.items():
                drawing.paste(_png(blob, size=CELL), self.body.sheets[kind].poses[index].rect)
            missing = tuple(index for index in missing if index not in edits)
        return drawing, missing

    def _generated_art(self, kind, part):
        key = self.body, kind, part
        if key not in self._art:
            sheet = self.body.sheets[kind]
            atlas = Image.new("RGBA", sheet.size)
            missing = []
            for index, pose in enumerate(sheet.poses):
                if retail_wardrobe.is_retail(part.item):
                    cell = retail_wardrobe.paint(part.item, part.variant, pose, kind)
                else:
                    cell = paint(part.item, part.variant, pose, _original(self.body, kind).crop(pose.rect))
                if cell is None:
                    missing.append(index)
                    continue
                if part.offset != (0, 0) and (bounds := cell.getbbox()):
                    x, y = part.offset
                    if not (0 <= bounds[0] + x and bounds[2] + x <= CELL[0]
                            and 0 <= bounds[1] + y and bounds[3] + y <= CELL[1]):
                        missing.append(index)
                        continue
                    cell = cell.transform(CELL, Image.Transform.AFFINE,
                                          (1, 0, -x, 0, 1, -y))
                atlas.alpha_composite(cell, pose.rect[:2])
            self._art[key] = atlas, tuple(missing)
        return self._art[key]

    def missing(self, kind, pose):
        return tuple(self.label(part.key) for part in self.equipped if pose in self.item_art(kind, part)[1])

    def composite(self, kind, pose=None):
        overlays = {}
        for part in self.equipped:
            layer = part.item.layer
            if layer not in overlays:
                overlays[layer] = Image.new("RGBA", self.body.sheets[kind].size)
            overlays[layer].alpha_composite(self.item_art(kind, part)[0])
        return self.body.composite(kind, pose, body=self._base(kind), overlays=overlays)


def _slot_priority(part):
    return max(SLOT_ORDER.index(slot) for slot in part.item.slots)


@lru_cache(maxsize=24)
def _original(body, kind):
    sheet = body.sheets[kind]
    return _png(sheet.raw, size=sheet.size, indexed=True)


def _name(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 64:
        raise ValueError("Enter a name between 1 and 64 characters")
    return value.strip()


def _validate_part(part):
    if part.variant not in part.item.variants:
        raise ValueError("Unknown item palette")
    if len(part.offset) != 2 or any(type(n) is not int or not -8 <= n <= 8 for n in part.offset):
        raise ValueError("Artwork offsets must be whole pixels from −8 to 8")


def character_bytes(character):
    retail_wardrobe.refuse_retail(character.equipped, "Saving")
    output = io.BytesIO()
    body = project_bytes(character.body)
    data = {"schema": SCHEMA, "namespace": "custom", "source": SOURCE, "name": character.name,
            "body_sha256": digest(body), "skin": character.skin,
            "names": character.names, "items": [], "overrides": []}
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("body.ffbody", body)
        for part in character.equipped:
            row = {"key": part.key, "variant": part.variant, "offset": part.offset,
                   "revision": part.item.revision, "artwork": {}}
            for kind in KINDS:
                drawing, missing = character._generated_art(kind, part)
                blob = _png_bytes(drawing)
                archive.writestr(f"{part.key}/{kind}.png", blob)
                row["artwork"][kind] = {"sha256": digest(blob), "missing": list(missing)}
            data["items"].append(row)
        for i, ((kind, part, index), blob) in enumerate(character.overrides.items()):
            archive.writestr(f"overrides/{i}.png", blob)
            data["overrides"].append({"kind": kind, "key": part.key, "variant": part.variant,
                                      "offset": part.offset, "pose": index, "sha256": digest(blob)})
        archive.writestr("character.json", json.dumps(data, sort_keys=True))
    return output.getvalue()


def open_character(path):
    path = Path(path)
    if path.suffix.casefold() == ".ffbody":
        return Character(load_project(path)[0]), None
    if path.suffix.casefold() != ".ffchar" or path.stat().st_size > MAX_MEMBER:
        raise ValueError("Choose an FFOracle custom character project")
    blob = path.read_bytes()
    with ZipFile(io.BytesIO(blob)) as archive:
        data = json.loads(_read_member(archive, "character.json"))
        if (data["schema"] != SCHEMA or data["namespace"] != "custom" or data["source"] != SOURCE):
            raise ValueError("Choose an FFOracle custom character project")
        body = _read_member(archive, "body.ffbody")
        if digest(body) != data["body_sha256"]:
            raise ValueError("Character body hash does not match")
        character = Character(decode_project(body))
        character.rename(data["name"])
        character.set_skin(data["skin"])
        for key, name in data["names"].items():
            character.rename_item(key, name)
        slots = set()
        for row in data["items"]:
            part = Equipped(row["key"], row["variant"], tuple(row["offset"]))
            _validate_part(part)
            if slots.intersection(part.item.slots) or row["revision"] != part.item.revision:
                raise ValueError("Character uses conflicting or incompatible wardrobe items")
            slots.update(part.item.slots)
            for kind, sheet in character.body.sheets.items():
                art = row["artwork"][kind]
                contents = _read_member(archive, f"{part.key}/{kind}.png")
                missing = art["missing"]
                if (digest(contents) != art["sha256"]
                        or any(type(n) is not int or not 0 <= n < len(sheet.poses) for n in missing)):
                    raise ValueError("Character artwork or pose coverage changed")
                character._art[character.body, kind, part] = _png(contents, size=sheet.size), tuple(missing)
            character.equip(part.key, part.variant)
            character.set_offset(part.key, *part.offset)
        for i, row in enumerate(data.get("overrides", [])):
            part = Equipped(row["key"], row["variant"], tuple(row["offset"]))
            contents = _read_member(archive, f"overrides/{i}.png")
            if digest(contents) != row["sha256"] or type(row["pose"]) is not int:
                raise ValueError("Invalid artwork for pose correction")
            character.override_pose(row["kind"], part, row["pose"], _png(contents, size=CELL))
    character._saved = character._state()
    character._undo.clear()
    return character, digest(blob)


def save_character(character, path, *, previous_hash=None):
    if Path(path).suffix.casefold() != ".ffchar":
        raise ValueError("Use the .ffchar extension")
    blob = character_bytes(character)
    if len(blob) > MAX_MEMBER:
        raise ValueError("Character project exceeds the size limit")
    checksum = save_project_bytes(blob, path, previous_hash=previous_hash)
    character._saved = character._state()
    return checksum


def export_sheet(character, kind, path):
    path = Path(path)
    if path.suffix.casefold() != ".png":
        raise ValueError("Use the .png extension")
    retail = any(retail_wardrobe.is_retail(part.item) for part in character.equipped)
    if retail and not retail_wardrobe.in_local(path):
        retail_wardrobe.refuse_retail(character.equipped, "Exporting here",
                                      f"Export into {retail_wardrobe.LOCAL} (local reference only) or remove them.")
    artwork = _png_bytes(character.composite(kind))
    with path.open("xb") as target:
        target.write(artwork)
    if retail:
        note = retail_wardrobe.export_note(character.equipped, path)
        note["kind"] = kind
        path.with_suffix(".retail.json").write_text(json.dumps(note, indent=1, ensure_ascii=False), encoding="utf-8")
