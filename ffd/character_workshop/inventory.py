"""Read-only adapters over existing FFOracle loaders. No extraction/cache writes."""
from __future__ import annotations

import io
from pathlib import Path
import re

from PIL import Image

from ..containers import parse_sp, load_obb_as_dict, convert_for_proper_mode
from ..mobile.images import entry_count, entry_image, variant_count
from .core import analyze_sheet, build_report, digest, identity
from .native_layout import ANDROID_MAP, CHARACTER, LAYOUT_MEMBERS, NativeLayouts


def load_source(path, platform):
    """Return original member bytes, source digest and its identity scope."""
    if path.is_dir():
        files = {}
        for member in sorted(path.iterdir()):
            name = member.name
            if platform == "custom":
                selected = member.suffix.lower() == ".png"
            else:
                selected = (name in LAYOUT_MEMBERS or name == "chpk.dat" or CHARACTER.fullmatch(name)
                            or (platform == "mobile" and re.fullmatch(r"mpk\d+\.dat", name))
                            or (platform == "android" and ANDROID_MAP.fullmatch(name)))
            if selected and member.is_file():
                files[name] = member.read_bytes()
        source_hash = digest(b"".join(n.encode()+b"\0"+bytes.fromhex(digest(b))
                                      for n, b in files.items()))
        return files, source_hash, "selected flat directory members"
    if platform == "custom":
        raise ValueError("Custom sources must be flat PNG directories")
    source_hash = digest(path.read_bytes())
    files = parse_sp(str(path)) if platform == "mobile" else load_obb_as_dict(str(path), mode="raw")
    return files, source_hash, "container bytes"


def decode_member(blob, provenance):
    if provenance["platform"] == "mobile":
        image = entry_image(blob, provenance["entry"], provenance["palette"], indexed=True)
        if image is None:
            raise ValueError("Unsupported or undecodable image")
        return image
    _, decoded, _ = convert_for_proper_mode(provenance["member"], blob)
    with Image.open(io.BytesIO(decoded)) as image:
        image.load()
        return image.copy()


def collect(mobile=(), android=(), custom=(), layouts=None):
    """Explicit version/source paths only; unsupported members remain coverage warnings.

    layouts maps source occurrence IDs to {frames, evidence}; run once to obtain IDs.
    Mobile known field dimensions receive a proposed 16x24 grid, never pose labels.
    """
    assets, sources, warnings = [], [], []
    layouts = layouts or {}

    def warn(path, member, error):
        # Pillow can include an ephemeral BytesIO address in decode errors.
        message = re.sub(r"0x[0-9A-Fa-f]+", "<address>", str(error))
        warnings.append({"source": str(path), "member": member, "message": message})

    def add(image, prov, resolver):
        layout = layouts.get(identity(prov))
        native = resolver.resolve(prov, image.size)
        if layout:
            row = analyze_sheet(image, prov, frames=layout["frames"], layout_evidence=layout["evidence"])
        elif native and native["frames"]:
            row = analyze_sheet(image, prov, frames=list(native["frames"]),
                                layout_evidence="Source-local native animation rectangles")
            row["layout"]["status"] = native["status"]
            for frame in row["layout"]["frames"]:
                frame["native_refs"] = native["frames"][tuple(frame["rect"])]
        elif prov["platform"] == "mobile" and image.size in ((80, 144), (80, 72), (64, 72), (48, 72)):
            frames = [[x, y, x+16, y+24] for y in range(0, image.height, 24)
                      for x in range(0, image.width, 16)]
            row = analyze_sheet(image, prov, frames=frames,
                                layout_evidence="dimension-based 16x24 field grid proposal; poses unverified")
            row["layout"]["status"] = "proposed"
        else:
            row = analyze_sheet(image, prov)
        if native:
            row["layout"]["native"] = {key: value for key, value in native.items() if key != "frames"}
        assets.append(row)

    for platform, paths in (("mobile", mobile), ("android", android), ("custom", custom)):
        for value in paths:
            path = Path(value).resolve()
            namespace = "custom" if platform == "custom" else "original"
            meta = {"path": str(path), "platform": platform, "namespace": namespace}
            sources.append(meta)
            try:
                files, source_hash, meta["identity_scope"] = load_source(path, platform)
                meta["sha256"] = source_hash
                resolver = NativeLayouts(platform, files, lambda name, error: warn(path, name, error))
                meta["related_metadata"] = resolver.member_hashes
                before = len(assets)

                def provenance(member, member_hash, **extra):
                    return {"source": str(path), "source_sha256": source_hash,
                            "member": member, "member_sha256": member_hash,
                            "platform": platform, "namespace": namespace, **extra}

                if platform == "mobile":
                    pack = files.get("chpk.dat")
                    if pack is None:
                        raise ValueError("chpk.dat unavailable")
                    pack_hash = digest(pack)
                    meta["pack_entries"] = entry_count(pack)
                    for entry in range(entry_count(pack)):
                        try:
                            for palette in range(variant_count(pack, entry)):
                                try:
                                    prov = provenance("chpk.dat", pack_hash, entry=entry, palette=palette)
                                    add(decode_member(pack, prov), prov, resolver)
                                except Exception as exc:
                                    warn(path, f"chpk:{entry}:palette:{palette}", exc)
                        except Exception as exc:
                            warn(path, f"chpk:{entry}", exc)
                else:
                    names = [n for n in sorted(files) if
                             (n.lower().endswith(".png") if platform == "custom" else CHARACTER.fullmatch(n))]
                    for name in names:
                        try:
                            blob = files[name]
                            prov = provenance(name, digest(blob))
                            add(decode_member(blob, prov), prov, resolver)
                        except Exception as exc:
                            warn(path, name, exc)
                meta["decoded_assets"] = len(assets)-before
                if not meta["decoded_assets"]:
                    warn(path, None, "No supported character images decoded")
            except Exception as exc:
                warn(path, None, exc)
    known = {a["id"] for a in assets}
    for key in sorted(set(layouts)-known):
        warnings.append({"layout_asset_id": key, "message": "Layout did not bind to a decoded occurrence"})
    return build_report(assets, sources, warnings)
