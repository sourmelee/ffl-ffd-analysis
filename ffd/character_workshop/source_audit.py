"""Metadata inventory of available containers and extracted copies."""
from collections import Counter, defaultdict
import hashlib
from pathlib import Path
import re
import struct
from zipfile import BadZipFile, ZipFile

from ..containers import load_obb_as_dict, parse_sp
from ..mobile.images import entry_count, variant_count
from .core import digest, identity
from .inventory import load_source
from .native_layout import CHARACTER, LAYOUT_MEMBERS, NativeLayouts

ANDROID_MONSTER = re.compile(r"mon\d+(?:_\d+)?\.(?:png|dat)")
RELATED = re.compile(r"(?:efcimg|feimg|sysimg)\d+.*|(?:ene|bip|btlefc|btlefc_sp|sysanm|feanm)\.dat")


def _families(files):
    return {"character": [name for name in sorted(files) if CHARACTER.fullmatch(name)],
            "monster": [name for name in sorted(files) if ANDROID_MONSTER.fullmatch(name)],
            "animation_and_tables": sorted(set(files) & LAYOUT_MEMBERS),
            "related": [name for name in sorted(files) if RELATED.fullmatch(name)]}


def _file_hash(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _pack_stats(blob):
    slots = entry_count(blob)
    if slots < 0 or (slots+1)*4 > len(blob):
        raise ValueError("Invalid picture pack directory")
    variants, details = 0, []
    for entry in range(slots):
        try:
            variants += variant_count(blob, entry)
        except (ValueError, KeyError, IndexError, OSError, BadZipFile) as exc:
            details.append({"entry": entry, "error": str(exc)})
    return {"slots": slots, "stored_palette_occurrences": variants,
            "member_sha256": digest(blob), "unreadable_entries": details}


def inventory_sources(android, mobile):
    results = []
    for platform, root in (("android", Path(android)), ("mobile", Path(mobile))):
        if not root.is_dir():
            results.append({"path": str(root), "platform": platform, "status": "unavailable"})
            continue
        folders = defaultdict(Counter)
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            suffix, name = path.suffix.casefold(), path.name
            if CHARACTER.fullmatch(name):
                folders[path.parent]["character"] += 1
            if ANDROID_MONSTER.fullmatch(name):
                folders[path.parent]["monster"] += 1
            if name in ("chpk.dat", "ene.dat"):
                folders[path.parent][name] += 1
            if suffix not in (".obb", ".sp", ".jar", ".apk", ".7z", ".jam"):
                continue
            row = {"path": str(path.resolve()), "platform": platform, "kind": suffix[1:],
                   "size_bytes": path.stat().st_size, "status": "indexed_metadata"}
            try:
                row["sha256"] = _file_hash(path)
                if suffix == ".obb":
                    files = load_obb_as_dict(str(path), mode="raw")
                    families = _families(files)
                    row["member_counts"] = {key: len(members) for key, members in families.items()}
                    row["character_member_set_sha256"] = identity(
                        [(name, digest(files[name])) for name in families["character"]])
                    row["animation_members"] = families["animation_and_tables"]
                elif suffix == ".sp":
                    files = parse_sp(str(path))
                    row["picture_packs"] = {n: _pack_stats(files[n]) for n in ("chpk.dat", "ene.dat") if n in files}
                    row["animation_members"] = sorted(set(files) & LAYOUT_MEMBERS)
                    if not files:
                        row["status"] = "unreadable"
                elif suffix in (".jar", ".apk"):
                    with ZipFile(path) as archive:
                        names = archive.namelist()
                    row["member_count"] = len(names)
                    row["character_members"] = _families(names)["character"]
                    row["embedded_bitmap_members"] = sorted(n for n in names if n.lower().endswith(".bmp"))
                else:
                    row["status"] = "unsupported_container" if suffix == ".7z" else "descriptor"
            except (ValueError, OSError, IndexError, struct.error, BadZipFile) as exc:
                row.update(status="unreadable", error=str(exc))
            results.append(row)
        for folder, counts in sorted(folders.items()):
            results.append({"path": str(folder.resolve()), "platform": platform, "kind": "directory",
                            "status": "extracted_or_derived_members", "member_counts": dict(counts)})
    return results


def excluded_layouts(census, read_source=load_source):
    """Recheck existing exclusions without rendering or rewriting the census."""
    by_source = defaultdict(list)
    for asset in census["assets"]:
        prov = asset["provenance"]
        if asset["layout"].get("native") and prov["namespace"] == "original":
            by_source[prov["platform"], prov["source"]].append(asset)
    rows = []
    for (platform, path), assets in sorted(by_source.items()):
        detail = {"platform": platform, "path": path, "reasons": Counter(), "missing": Counter(), "warnings": []}
        try:
            files, hash_value, _ = read_source(Path(path), platform)
            if any(row["provenance"]["source_sha256"] != hash_value for row in assets):
                raise ValueError("Source changed since census")
            resolver = NativeLayouts(platform, files, lambda name, error: detail["warnings"].append(str(error)))
            for asset in assets:
                current = resolver.resolve(asset["provenance"], asset["size"])
                if not current:
                    continue
                detail["reasons"].update(current["excluded_reasons"])
                detail["missing"].update(f"{r['member']}:{r['record']}" for r in current["missing_records"])
        except (ValueError, OSError, KeyError, struct.error) as exc:
            detail["warnings"].append(str(exc))
        rows.append(detail)
    return rows
