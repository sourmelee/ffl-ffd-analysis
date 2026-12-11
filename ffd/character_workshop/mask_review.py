"""Read-only mask previews and new-file review exports for FFOracle."""
from pathlib import Path
import json

from PIL import Image, ImageDraw

from .core import digest, identity
from .inventory import decode_member, load_source


def load_sheet(asset, get_source=load_source, *, check_source=True):
    provenance = asset["provenance"]
    path = Path(provenance["source"])
    files, source_hash, _ = get_source(path, provenance["platform"])
    if check_source and source_hash != provenance["source_sha256"]:
        raise ValueError("Source changed since this census. Run a fresh census before review.")
    blob = files.get(provenance["member"])
    if blob is None or digest(blob) != provenance["member_sha256"]:
        raise ValueError("Image member is missing or changed since this census.")
    image = decode_member(blob, provenance)
    if list(image.size) != asset["size"]:
        raise ValueError("Decoded dimensions differ from the census.")
    return image


def frame_and_mask(sheet, candidate):
    """Validate the mask and return a source crop and its binary mask."""
    rect = candidate["frame_rect"]
    if (len(rect) != 4 or any(type(v) is not int for v in rect)
            or not 0 <= rect[0] < rect[2] <= sheet.width
            or not 0 <= rect[1] < rect[3] <= sheet.height):
        raise ValueError("Review crop lies outside the source sheet")
    frame = sheet.crop(tuple(rect)).convert("RGBA")
    mask = Image.new("L", frame.size)
    pen = ImageDraw.Draw(mask)
    for y, x, length in candidate["mask_runs"]:
        if (any(type(v) is not int for v in (y, x, length))
                or not 0 <= y < frame.height or not 0 <= x < x+length <= frame.width):
            raise ValueError("Review mask lies outside the frame")
        pen.line((x, y, x+length-1, y), fill=255)
    return frame, mask


def previews(sheet, candidate):
    """Source crop, tinted mask overlay, and isolated original pixels."""
    frame, mask = frame_and_mask(sheet, candidate)
    isolated = Image.composite(frame, Image.new("RGBA", frame.size), mask)
    tint = Image.new("RGBA", frame.size, (25, 220, 180))
    tint.putalpha(mask.point(lambda a: a // 2))
    return frame, Image.alpha_composite(frame, tint), isolated


def footprint(mask, scale=1):
    """Translation-invariant binary outline used to shortlist visual comparisons."""
    left, top, right, bottom = mask["bounds"]
    runs = sorted(((y-top)*scale+i, (x-left)*scale, length*scale)
                  for y, x, length in mask["mask_runs"] for i in range(scale))
    return identity(((right-left)*scale, (bottom-top)*scale, runs))


def write_review(path, report_path, report, review, *, create_parent=False, compact=False):
    path = Path(path).resolve()
    root = Path(__file__).resolve().parents[2]
    protected = [root / name for name in ("ffd", "tools", "data", "baked", "tests", "docs")]
    protected.extend(Path(source["path"]).resolve() for source in report["sources"])
    protected.append(Path(report_path).resolve())
    if (path.suffix.lower() != ".json" or
            any(path == p or (p.is_dir() and path.is_relative_to(p)) for p in protected)):
        raise ValueError("Save the review as a new JSON file outside the source and recipe folders.")
    if create_parent:
        path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(review, stream, indent=None if compact else 2, sort_keys=True,
                  separators=(",", ":") if compact else None)
        stream.write("\n")
