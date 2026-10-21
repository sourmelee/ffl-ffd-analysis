"""Deterministic JSON, concise Markdown, and optional headless review sheets."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw


def json_text(report):
    return json.dumps(report, sort_keys=True, ensure_ascii=False, indent=2,
                      allow_nan=False) + "\n"


def markdown_summary(report):
    if report.get("mode") == "assess-context":
        from .context_reporting import markdown_context_assessment
        return markdown_context_assessment(report)
    if report.get("mode") == "fuzzy":
        from .fuzzy_reporting import markdown_fuzzy
        return markdown_fuzzy(report)
    if report.get("mode") == "map-context":
        from .map_context_reporting import markdown_map_context
        return markdown_map_context(report)
    if report.get("mode") == "leave-one-out":
        from .leave_one_out_reporting import markdown_leave_one_out
        return markdown_leave_one_out(report)
    s = report["summary"]
    rows = "\n".join(f"| {key.replace('_', ' ')} | {value} |" for key, value in s.items())
    chapters = "\n".join(f"- `{c['chapter']}`: {c['indexed_cpk_entries']} indexed entries; "
        f"slot `{c['slot']}`." for c in report["chapter_inventory"])
    relations = [e for e in report["edges"] if e["relation"] in ("subset", "superset", "reordered")]
    examples = "\n".join(f"- `{e['source']}` → `{e['destination']}`: **{e['relation']}**, "
        f"{e['shared_unique_visible']} shared distinct visible tiles; "
        f"{e['reordered_unambiguous_pairs']} unambiguous position changes."
        for e in relations[:12]) or "- No supported reordered/subset/superset sheet pairs."
    warnings = "\n".join(f"- `{w['source']}` ({w['stage']}): {w['message']}"
                         for w in report["warnings"][:20]) or "- None."
    palette_section = "Palette-independent matching is NOT STARTED in this exact-only report."
    if report["methods"]["palette_independent"] == "COMPLETE":
        palette_section = """Palette-independent matching compares first-seen colour equality
patterns plus exact alpha. Alpha-mask equality alone never creates a match.
Recolour candidates remain separate from exact pixels and do not merge families.
Global colour mappings are checked across shared tiles: conflicts or unresolved
colour alternatives lower confidence and prevent a palette-only revision claim.
Duplicate cell identities remain ambiguous even when their palette mapping agrees.

Native palette table survival and colour-order differences are inventoried
separately. An authored custom palette stays manual even when an equal native
table exists elsewhere; no target chapter shipping is inferred."""
    return f"""# Tileset genealogy — milestone {report['milestone']}

Read-only exact-content and optional palette-pattern analysis. A family is a reviewable candidate graph;
historical descent is not established. Native dimensions are preserved: Mobile
16×16 and Android 32×32 hashes are not treated as equal through rescaling.

## Inventory and matching

| Metric | Count |
| --- | ---: |
{rows}

Distinct visible tiles exclude fully transparent cells. Cross-chapter occurrence
counts include palette occurrences and duplicate visible cells; they are not
unique historical tile counts. Reordered pairs sum unique-within-pair cell matches
over compared sheet pairs. Subset/superset describes distinct nontransparent
artwork, with multiplicity reported separately in JSON.

## Sources

{chapters}

Unassigned slots are intentional: filenames are retained without inferring a
story chapter or silently aliasing Chapter1 to Prologue. Explicit `--sp SLOT=PATH`
can supply the user's slot assignment for additional manual-evidence lookup.

## Review examples

{examples}

## Evidence and preservation

Manual overrides are authoritative seeds. Existing statistical links are weaker;
numeric fallback is recorded only as a heuristic. Android links do not imply cell
identity. Saved recipes, custom palettes, force-Android cells and remaps are kept
verbatim under `existing_evidence`; their pixels are not added as native donors.
Disagreements are reported and the manual answer is retained.

Canonical tiles group equal visible pixels, retaining every occurrence. Duplicate
placements remain ambiguous. Blank/flat cells cannot seed a family. Connected
components can contain reused modular material and require review; connectivity
does not establish that every sheet in a group is the same historical environment.

{palette_section}

Use separate `fuzzy`, `map-context` and `leave-one-out` commands for review-only
redraw candidates, conservative map/cell correspondence and held-out validation.
Map references are parsed header usage only; unobserved Android
variants are not asserted to be unused by the whole game. Native palette counts
follow the existing reader and are not independently format-validated here.

## Warnings ({len(report['warnings'])})

{warnings}
"""


def write_reports(report, out: Path, summary: Path):
    out.parent.mkdir(parents=True, exist_ok=True)
    summary.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json_text(report), encoding="utf-8")
    summary.write_text(markdown_summary(report), encoding="utf-8")


def contact_sheets(report, corpus, directory: Path, limit=8):
    """Whole-sheet review only, never imply unimplemented per-cell correspondence."""
    directory.mkdir(parents=True, exist_ok=True)
    artifacts = []
    candidates = [f for f in report["canonical_families"] if len(f["mobile_sheets"]) > 1]
    candidates.sort(key=lambda f: (not f["ambiguous"], f["id"]))
    for family in candidates[:limit]:
        # One occurrence per chapter, then additional palette/source candidates.
        members, seen = [], set()
        by_id = {s.id: s for s in corpus.sheets}
        for member in family["mobile_sheets"]:
            chapter = by_id[member].chapter
            if chapter not in seen:
                members.append(member)
                seen.add(chapter)
        members = members[:8] + family["android_sheets"][:4]
        members = [s for s in members if s in corpus.images]
        if not members:
            continue
        panel_w, panel_h = 330, 360
        canvas = Image.new("RGB", (panel_w * min(4, len(members)),
            70 + panel_h * ((len(members) + 3) // 4)), "#20252d")
        draw = ImageDraw.Draw(canvas)
        draw.text((12, 8), "Exact-content candidate family (historical descent not established)", fill="white")
        draw.text((12, 28), "Android panels: existing mapping evidence; no cell identity implied", fill="#aabbcc")
        for i, member in enumerate(members):
            x, y = (i % 4) * panel_w, 70 + (i // 4) * panel_h
            image = corpus.images[member].copy()
            image.thumbnail((256, 256), Image.Resampling.NEAREST)
            canvas.paste(image, (x+12, y+68), image)
            # Identifiers contain ASCII source labels in the retail corpus.
            label = member.encode("ascii", "backslashreplace").decode("ascii")
            draw.text((x+10, y+3), label[:48], fill="white")
            draw.text((x+10, y+20), label[48:96], fill="white")
            mapping = by_id[member].metadata.get("android_mapping", {})
            draw.text((x+10, y+40), mapping.get("evidence_type", "original Android")
                      + " / " + mapping.get("confidence", "inventory"), fill="#aabbcc")
        name = "family-" + hashlib.sha256(family["id"].encode()).hexdigest()[:16] + ".png"
        path = directory / name
        canvas.save(path)
        artifacts.append({"family": family["id"], "file": name,
                          "sheets": members, "kind": "whole_sheet_review"})
    artifacts.extend(palette_contact_sheets(report, corpus, directory, limit))
    (directory / "index.json").write_text(json_text(artifacts), encoding="utf-8")
    return artifacts


def palette_contact_sheets(report, corpus, directory, limit=8):
    """Native tile crops make recolour candidates auditable without a GUI."""
    sheets = {s.id: s for s in corpus.sheets}
    edges = sorted(report.get("palette_relationships", []), key=lambda e: (
        e["confidence"] != "MEDIUM", e["manual_family_conflict"],
        e["source_family"] == e["destination_family"], e["source"], e["destination"]))
    artifacts = []
    for edge in edges[:limit]:
        if any(s not in corpus.images for s in (edge["source"], edge["destination"])):
            continue
        matches = edge["matches"][:6]
        canvas = Image.new("RGB", (780, 110 + 175 * len(matches)), "#20252d")
        draw = ImageDraw.Draw(canvas)
        draw.text((10, 8), "Palette-pattern candidates; historical identity requires review", fill="white")
        draw.text((10, 26), edge["relation"] + " / " + edge["confidence"] + " / "
                  + edge["global_color_mapping"]["status"], fill="#aabbcc")
        for col, key in enumerate(("source", "destination")):
            label = edge[key].encode("ascii", "backslashreplace").decode("ascii")
            draw.text((10 + col*390, 48), label[:62], fill="white")
            draw.text((10 + col*390, 64), label[62:124], fill="white")
        for row, match in enumerate(matches):
            for col, key in enumerate(("source", "destination")):
                sheet = sheets[edge[key]]
                cells = match[key + "_cells"]
                cell = cells[0]  # Preview one sample; all alternatives stay labeled.
                x, y = cell % sheet.columns * sheet.cell_width, cell // sheet.columns * sheet.cell_height
                crop = corpus.images[sheet.id].crop((x, y, x+sheet.cell_width, y+sheet.cell_height))
                crop = crop.resize((128, 128), Image.Resampling.NEAREST)
                left, top = 12 + col*390, 96 + row*175
                canvas.paste(crop, (left, top), crop)
                draw.text((left+140, top+8), "cells " + ",".join(map(str, cells[:12])), fill="white")
                draw.text((left+140, top+26), match["occurrence_identity"], fill="#aabbcc")
                if len(cells) > 1:
                    draw.text((left+140, top+44), "sample only; alternatives retained", fill="#aabbcc")
        name = "palette-" + hashlib.sha256((edge["source"] + "|" + edge["destination"]).encode()).hexdigest()[:16] + ".png"
        canvas.save(directory / name)
        artifacts.append({"file": name, "kind": "palette_tile_review",
            "source": edge["source"], "destination": edge["destination"],
            "relation": edge["relation"], "confidence": edge["confidence"],
            "geometry_groups": [m["canonical_geometry"] for m in matches]})
    return artifacts
