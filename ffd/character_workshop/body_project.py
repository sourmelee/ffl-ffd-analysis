"""Custom body template import, editable layers and portable project storage."""
from dataclasses import dataclass
import io
import json
import os
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image, ImageDraw

from .core import digest

TEMPLATE_SCHEMA = "fforacle.character_workshop.blank_bodies/1"
PROJECT_SCHEMA = "fforacle.character_workshop.body_project/1"
CELL = (16, 24)
KINDS = {"field": (5, 6), "battle": (7, 2)}
LAYERS = ("Rear accessories", "Rear hair", "Body", "Clothing", "Front hair", "Front accessories")
EDITABLE = tuple(layer for layer in LAYERS if layer != "Body")
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TEMPLATES = ROOT / "local" / "FFOracle-Blank-Bodies"
PROJECTS = ROOT / "local" / "character_workshop" / "body_projects"
MAX_MEMBER = 2 * 1024 * 1024


@dataclass(frozen=True)
class Pose:
    rect: tuple
    facing: str
    motion: str
    anchors: dict


@dataclass(frozen=True)
class BodySheet:
    kind: str
    size: tuple
    grid: tuple
    poses: tuple
    raw: bytes

    def metadata(self):
        return {"grid": list(self.grid), "size": list(self.size),
                "slots": [{"index": n, "cell": [n % self.grid[0], n // self.grid[0]],
                           "rect": list(pose.rect), "facing": pose.facing, "pose": pose.motion,
                           "anchors": pose.anchors} for n, pose in enumerate(self.poses)]}


def _local_name(name):
    p = PurePosixPath(name.replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts or ":" in p.as_posix() or not p.name:
        raise ValueError("Body pack file must be inside the pack")
    return p


def _read_local(directory, name):
    file = (directory / _local_name(name)).resolve()
    if not file.is_relative_to(directory.resolve()) or file.stat().st_size > MAX_MEMBER:
        raise ValueError("Body pack file lies outside the pack or is too large")
    return file.read_bytes()


def _read_member(archive, name):
    info = archive.getinfo(name)
    if info.file_size > MAX_MEMBER:
        raise ValueError("Archive member exceeds the size limit")
    with archive.open(info) as file:
        return file.read()


def _png(blob, *, size=None, small=False, indexed=False):
    if len(blob) > MAX_MEMBER:
        raise ValueError("PNG exceeds the size limit")
    with Image.open(io.BytesIO(blob)) as image:
        if image.format != "PNG" or getattr(image, "n_frames", 1) != 1:
            raise ValueError("Choose a single-image PNG")
        if size and image.size != size:
            raise ValueError(f"PNG must be {size[0]} × {size[1]} pixels")
        if small and (image.width > CELL[0] or image.height > CELL[1]):
            raise ValueError(f"Pose artwork must fit a {CELL[0]} × {CELL[1]} cell")
        if indexed and (image.mode != "P" or image.info.get("transparency") != 0):
            raise ValueError("Body base must be an indexed PNG with transparent index 0")
        return image.convert("RGBA")


def read_artwork(path, *, size=None, small=False):
    return _png(_read_local(path.parent, path.name), size=size, small=small)


def _sheet(kind, data, blob):
    cols, rows = KINDS[kind]
    size = cols*CELL[0], rows*CELL[1]
    if tuple(data["grid"]) != (cols, rows) or tuple(data["size"]) != size:
        raise ValueError(f"Unsupported {kind} body grid")
    _png(blob, size=size, indexed=True)
    slots = data["slots"]
    if len(slots) != cols*rows:
        raise ValueError("Body grid must describe every pose")
    poses = []
    for i, slot in enumerate(slots):
        col, row = i % cols, i // cols
        x, y = col*CELL[0], row*CELL[1]
        rect = x, y, x+CELL[0], y+CELL[1]
        if slot["index"] != i or tuple(slot["cell"]) != (col, row) or tuple(slot["rect"]) != rect:
            raise ValueError("Invalid body pose rectangle")
        anchors = {}
        for key, point in slot["anchors"].items():
            if point is not None and (len(point) != 2 or any(
                    type(v) is not int or not 0 <= v < bound for v, bound in zip(point, CELL))):
                raise ValueError("Body attachment point lies outside its pose")
            anchors[key] = None if point is None else tuple(point)
        if any(not isinstance(slot[key], str) or not slot[key] for key in ("facing", "pose")):
            raise ValueError("Body pose needs a facing and a name")
        poses.append(Pose(rect, slot["facing"], slot["pose"], anchors))
    return BodySheet(kind, size, (cols, rows), tuple(poses), blob)


def _templates(data, read):
    if (not isinstance(data, dict) or data.get("schema") != TEMPLATE_SCHEMA or data.get("namespace") != "custom"
            or data.get("pixel_origin") != "original_authored" or tuple(data.get("cell_size", ())) != CELL
            or tuple(data.get("layer_order_bottom_to_top", ())) != LAYERS):
        raise ValueError("Choose a custom FFOracle blank body pack")
    bodies = {}
    for item in data["sheets"]:
        name, kind = item["body_type"], item["sheet"]
        if not isinstance(name, str) or not name.strip() or len(name) > 64 or kind not in KINDS:
            raise ValueError("Invalid body name or sheet kind")
        sheets = bodies.setdefault(name, {})
        if kind in sheets:
            raise ValueError("Duplicate sheet in body pack")
        sheets[kind] = _sheet(kind, item, read(item["base"]))
    if not bodies or any(set(sheets) != set(KINDS) for sheets in bodies.values()):
        raise ValueError("Each body needs field and battle sheets")
    return bodies


def load_templates(path):
    path = Path(path)
    if path.suffix.casefold() == ".zip":
        with ZipFile(path) as archive:
            names = [name for name in archive.namelist() if PurePosixPath(name).name == "Anchors.json"]
            if len(names) != 1:
                raise ValueError("Body ZIP must contain one Anchors.json")
            parent = _local_name(names[0]).parent
            return _templates(json.loads(_read_member(archive, names[0])),
                              lambda name: _read_member(archive, (parent / _local_name(name)).as_posix()))
    manifest = path/"Anchors.json" if path.is_dir() else path
    return _templates(json.loads(_read_local(manifest.parent, manifest.name)),
                      lambda name: _read_local(manifest.parent, name))


class BodyProject:
    def __init__(self, body_type, sheets):
        self.body_type = body_type
        self.sheets = dict(sheets)
        self.visible = set(EDITABLE)
        self.layers = {(kind, layer): Image.new("RGBA", sheet.size)
                       for kind, sheet in sheets.items() for layer in EDITABLE}
        self._bases = {kind: _png(sheet.raw, size=sheet.size, indexed=True) for kind, sheet in sheets.items()}
        self.history = []
        self.dirty = False

    def composite(self, kind, pose=None, *, body=None, overlays=None):
        rect = self.sheets[kind].poses[pose].rect if pose is not None else (0, 0, *self.sheets[kind].size)
        result = Image.new("RGBA", (rect[2]-rect[0], rect[3]-rect[1]))
        for layer in LAYERS:
            if layer == "Body":
                result.alpha_composite((self._bases[kind] if body is None else body).crop(rect))
            else:
                if overlays and layer in overlays:
                    result.alpha_composite(overlays[layer].crop(rect))
                if layer in self.visible:
                    result.alpha_composite(self.layers[kind, layer].crop(rect))
        return result

    def set_visible(self, layer, visible):
        if layer not in EDITABLE:
            raise ValueError("Only artwork layers have visibility controls")
        if visible != (layer in self.visible):
            if visible:
                self.visible.add(layer)
            else:
                self.visible.remove(layer)
            self.dirty = True

    def remember(self, kind, layer):
        self.history.append(((kind, layer), self.layers[kind, layer].copy()))
        if len(self.history) > 20:
            self.history.pop(0)
        self.dirty = True

    def undo(self):
        if self.history:
            key, image = self.history.pop()
            self.layers[key] = image
            self.dirty = True
            return key
        return None

    def paint(self, kind, pose, layer, start, end, color):
        px, py, right, bottom = self.sheets[kind].poses[pose].rect
        if any(not (0 <= x < right-px and 0 <= y < bottom-py) for x, y in (start, end)):
            raise ValueError("Paint inside the selected pose")
        draw = ImageDraw.Draw(self.layers[kind, layer])
        draw.line((px+start[0], py+start[1], px+end[0], py+end[1]), fill=color)

    def place_artwork(self, kind, pose, layer, art, x, y):
        px, py, right, bottom = self.sheets[kind].poses[pose].rect
        if not (0 <= x <= right-px-art.width and 0 <= y <= bottom-py-art.height):
            raise ValueError("Artwork would cross the edge of this pose. Choose an inside position.")
        self.remember(kind, layer)
        self.layers[kind, layer].alpha_composite(art.convert("RGBA"), (px+x, py+y))

    def import_sheet(self, kind, layer, art):
        if art.size != self.sheets[kind].size:
            raise ValueError("Artwork must match the selected sheet dimensions")
        self.remember(kind, layer)
        self.layers[kind, layer].alpha_composite(art.convert("RGBA"))

    def clear_pose(self, kind, pose, layer):
        self.remember(kind, layer)
        self.layers[kind, layer].paste((0, 0, 0, 0), self.sheets[kind].poses[pose].rect)


def _png_bytes(image):
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def project_bytes(project):
    buffer = io.BytesIO()
    manifest = {"schema": PROJECT_SCHEMA, "namespace": "custom", "body_type": project.body_type,
                "visible": sorted(project.visible), "sheets": {}}
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for kind, sheet in project.sheets.items():
            base = f"{kind}/body.png"
            archive.writestr(base, sheet.raw)
            artwork = {}
            for index, layer in enumerate(EDITABLE):
                name = f"{kind}/layer-{index}.png"
                blob = _png_bytes(project.layers[kind, layer])
                archive.writestr(name, blob)
                artwork[layer] = {"member": name, "sha256": digest(blob)}
            manifest["sheets"][kind] = {**sheet.metadata(), "base": base,
                                        "base_sha256": digest(sheet.raw), "layers": artwork}
        archive.writestr("project.json", json.dumps(manifest, sort_keys=True, separators=(",", ":")))
    return buffer.getvalue()


def load_project(path):
    path = Path(path)
    if path.stat().st_size > MAX_MEMBER:
        raise ValueError("Body project exceeds the size limit")
    blob = path.read_bytes()
    return decode_project(blob), digest(blob)


def decode_project(blob):
    with ZipFile(io.BytesIO(blob)) as archive:
        data = json.loads(_read_member(archive, "project.json"))
        if not isinstance(data, dict) or data.get("schema") != PROJECT_SCHEMA or data.get("namespace") != "custom":
            raise ValueError("Choose a custom body project")
        name = data.get("body_type")
        if not isinstance(name, str) or not name.strip() or len(name) > 64:
            raise ValueError("Invalid project body name")
        if set(data["sheets"]) != set(KINDS) or set(data["visible"]) - set(EDITABLE):
            raise ValueError("Invalid sheets or layers in project")
        sheets, layers = {}, {}
        for kind, row in data["sheets"].items():
            base = _read_member(archive, row["base"])
            if digest(base) != row["base_sha256"] or set(row["layers"]) != set(EDITABLE):
                raise ValueError("Project body or layer manifest changed")
            sheet = sheets[kind] = _sheet(kind, row, base)
            for layer, member in row["layers"].items():
                art = _read_member(archive, member["member"])
                if digest(art) != member["sha256"]:
                    raise ValueError("Project artwork hash does not match")
                layers[kind, layer] = _png(art, size=sheet.size)
    project = BodyProject(name, sheets)
    project.layers = layers
    project.visible = set(data["visible"])
    return project


def save_project(project, path, *, previous_hash=None):
    checksum = save_project_bytes(project_bytes(project), path, previous_hash=previous_hash)
    project.dirty = False
    return checksum


def save_project_bytes(blob, path, *, previous_hash=None):
    path = Path(path)
    if previous_hash is None:
        with path.open("xb") as file:
            file.write(blob)
    else:
        # A previous save can be updated. Save As is required for a changed file.
        if not path.is_file() or digest(path.read_bytes()) != previous_hash:
            raise ValueError("Project changed on disk. Save a new copy.")
        temp = None
        try:
            with NamedTemporaryFile(dir=path.parent, delete=False) as file:
                temp = Path(file.name)
                file.write(blob)
            if digest(path.read_bytes()) != previous_hash:
                raise ValueError("Project changed on disk. Save a new copy.")
            os.replace(temp, path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    return digest(blob)
