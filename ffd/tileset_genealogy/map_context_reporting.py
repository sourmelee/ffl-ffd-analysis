"""Headless review of map identity evidence and coordinate candidates."""
import hashlib
import json

from PIL import Image, ImageDraw


def markdown_map_context(report):
    metrics = "\n".join(f"| {k.replace('_',' ')} | {v} |" for k,v in report["summary"].items())
    examples = "\n".join(f"- `{p['mobile']}` → `{p['android']}`: {p['status']}; "
        f"{p['metrics']['independent_content_tiles']} distinct drawing witnesses, "
        f"{p['metrics']['anchor_positions']} aligned anchor positions."
        for p in report["map_pairs"][:12]) or "- No map pair passed the confirmation/content gates."
    return f"""# Map-context tileset correspondence — milestone 4

This is reviewable correspondence evidence. No family, manual mapping, palette,
converter output or reconstruction provenance is changed.

| Metric | Count |
| --- | ---: |
{metrics}

## Pairing policy

Numeric map IDs, dimensions and primary MC IDs do not establish identity. The
automatic gate requires equal full-map repetition topology, configured static
cell references, at least {report['policy']['min_anchor_tiles']} distinct drawing
witnesses and {report['policy']['min_anchor_positions']} aligned positions,
coverage ≥ {report['policy']['min_anchor_coverage']}, spatial spread, no manual
disagreement, and a unique qualifying Android candidate. Ties remain ambiguous.
Automatic pairs are strong content candidates, never human-confirmed history.

Explicit confirmations may supply layer alignment and evidence for redrawn maps.
Their source hashes are checked when supplied. Unconfirmed manifest rows block
automatic promotion of those specific pairs. Existing CPK overrides, saved cell
remaps, flips, force-Android cells and remote-source recipes remain input evidence.
Unknown remote sources are not reinterpreted; disagreements require review.

## Accepted evidence examples

{examples}

## Coordinate interpretation

Edges retain native Mobile chapter/CPK/palette/cell and Android MC/variant/cell,
full map-pair IDs, layer/slot coordinates, neighbourhood counts, ambiguity and
manual disagreements. Up to eight coordinates are shown per edge; the complete
coordinate stream count and SHA-256 permit reproduction from the hashed source
maps. Cell position in a sheet is never assumed equal between platforms.

An edge's own drawing is excluded from its independent witness count. Unknown or
animated base cells cannot establish automatic identity. Their raw references may
still appear in qualified/confirmed coordinate evidence, labelled as base cells.
Original Android pixels retain Android provenance; 32-to-16 projected pixels are
used solely as content witnesses. A coordinate-supported redraw candidate is not
a recovered Mobile pixel or a fuzzy-image match.

The original manual answers remain authoritative. One-to-many cell relationships
stay ambiguous, and every edge requires review before use in a converter or donor
plan. The held-out chapter experiment is unchanged and does not consume this graph.

Warnings: {len(report['warnings'])}. Full structured details are in JSON.
"""


def write_map_reviews(report, corpus, directory, limit=8):
    directory.mkdir(parents=True, exist_ok=True)
    sheets = {s.id:s for s in corpus.sheets}
    tiles = {t.id:t for t in corpus.tiles}
    edges = sorted(report["map_context_evidence"], key=lambda e: (
        not e["ambiguous_cell_identity"], not e["sheet_cell_reordered"],
        e["visual_or_manual_witness"] != "NO_STATIC_VISUAL_MATCH", e["source"], e["destination"]))
    artifacts = []
    for offset in range(0, min(len(edges), limit*6), 6):
        selected = edges[offset:offset+6]
        canvas = Image.new("RGB", (800, 60 + 180*len(selected)), "#20252d")
        draw = ImageDraw.Draw(canvas)
        draw.text((10,10), "Map-coordinate candidates: original Mobile -> original Android", fill="white")
        draw.text((10,28), "Review required; pixels/provenance/mappings are unchanged", fill="#aabbcc")
        for row, edge in enumerate(selected):
            for col, key in enumerate(("source", "destination")):
                tile = tiles[edge[key]]; sheet = sheets[tile.sheet_id]
                image = corpus.images.get(sheet.id)
                left, top = 12+col*400, 60+row*180
                label = edge[key].encode("ascii","backslashreplace").decode("ascii")
                draw.text((left,top), label[-63:], fill="white")
                if image is not None:
                    x,y = tile.column*sheet.cell_width, tile.row*sheet.cell_height
                    crop = image.crop((x,y,x+sheet.cell_width,y+sheet.cell_height)).resize((128,128),Image.Resampling.NEAREST)
                    canvas.paste(crop,(left,top+22),crop)
                draw.text((left+140,top+26), edge["confidence"] + " / " + str(edge["coordinate_count"])+" coordinates",fill="white")
                draw.text((left+140,top+44), "AMBIGUOUS" if edge["ambiguous_cell_identity"] else "candidate",fill="#aabbcc")
                draw.text((left+140,top+80), str(edge["independent_witness_tiles"])+" other drawing witnesses",fill="#aabbcc")
                if edge["coordinate_samples"]:
                    c = edge["coordinate_samples"][0]
                    draw.text((left+140,top+62), f"map ({c['x']},{c['y']}) layers {c['mobile_layer']}->{c['android_layer']}",fill="#aabbcc")
        name = "map-cells-" + hashlib.sha256(str(offset).encode()).hexdigest()[:12]+".png"
        canvas.save(directory/name)
        artifacts.append({"file":name,"kind":"map_coordinate_review","edges":[
            {"source":e["source"],"destination":e["destination"]} for e in selected]})
    # Even rejected/tied map proposals need usable review material. These pages
    # do not emit graph edges or pretend the depicted coordinates are confirmed.
    from .map_context import _Tiles
    refs = _Tiles(corpus)
    accepted = {p["id"] for p in report["map_pairs"]}
    proposals_for_review = sorted((p for p in report["map_pair_candidates"] if p["id"] not in accepted),
        key=lambda p: (-p["metrics"]["independent_content_tiles"], -p["metrics"]["anchor_positions"], p["id"]))
    for pair in proposals_for_review:
        if len(artifacts) >= limit:
            break
        a, b = corpus.map_data[pair["mobile"]], corpus.map_data[pair["android"]]
        cells = {}
        for left, right in pair["layers"]:
            for i, (sw, dw) in enumerate(zip(a.layers[left], b.layers[right])):
                src, dst = refs.ref(a, sw), refs.ref(b, dw)
                if src and dst:
                    key = src["tile"].id, dst["tile"].id
                    if key not in cells:
                        cells[key] = (src, dst, left, right, i, refs.witness(src, dst))
        selected = sorted(cells.values(), key=lambda c: (c[5] is None, c[0]["tile"].id, c[1]["tile"].id))[:6]
        if not selected:
            continue
        canvas = Image.new("RGB", (800, 140+160*len(selected)), "#20252d")
        draw = ImageDraw.Draw(canvas)
        draw.text((10,10), "UNCONFIRMED map-layout proposal: " + pair["status"], fill="#ffcc88")
        draw.text((10,30), pair["mobile"].encode("ascii","backslashreplace").decode("ascii"), fill="white")
        draw.text((10,50), pair["android"], fill="white")
        m = pair["metrics"]
        draw.text((10,72), f"{m['independent_content_tiles']} drawings / {m['anchor_positions']} anchors; coverage {m['anchor_coverage']}; conflicts {m['manual_disagreements']}", fill="white")
        draw.text((10,94), "Selected native cell crops at aligned positions; this page does not confirm map identity", fill="#aabbcc")
        for row, (src, dst, left_layer, right_layer, i, witness) in enumerate(selected):
            for col, ref in enumerate((src, dst)):
                tile, sheet = ref["tile"], ref["sheet"]
                image = corpus.images.get(sheet.id)
                left, top = 12+col*400, 140+row*160
                draw.text((left,top), tile.id[-63:].encode("ascii","backslashreplace").decode("ascii"), fill="white")
                if image is not None:
                    x, y = tile.column*sheet.cell_width, tile.row*sheet.cell_height
                    crop = image.crop((x,y,x+sheet.cell_width,y+sheet.cell_height)).resize((112,112),Image.Resampling.NEAREST)
                    canvas.paste(crop,(left,top+22),crop)
                draw.text((left+120,top+28), f"map ({i%a.width},{i//a.width}) layer {left_layer}->{right_layer}", fill="white")
                draw.text((left+120,top+46), witness or "NO STATIC VISUAL MATCH", fill="#aabbcc")
        name = "map-proposal-" + pair["id"].rsplit("/",1)[-1][:12]+".png"
        canvas.save(directory/name)
        artifacts.append({"file":name, "kind":"unconfirmed_map_pair_review", "map_pair":pair["id"],
            "mobile":a.id, "android":b.id, "status":pair["status"], "metrics":pair["metrics"]})
    maps = {m["id"]:m for m in report["map_inventory"]}
    proposals = {"format_version":1,"comment":"Generated review proposals, not human confirmations.",
        "pairs":[{"mobile":p["mobile"],"android":p["android"],"layers":p["layers"],
                  "mobile_sha256":maps[p["mobile"]]["raw_sha256"],
                  "android_sha256":maps[p["android"]]["raw_sha256"],
                  "confirmed":False,"evidence":""} for p in report["map_pair_candidates"]]}
    (directory/"map-pair-review-proposals.json").write_text(json.dumps(proposals,indent=2),encoding="utf-8")
    (directory/"index.json").write_text(json.dumps(artifacts,indent=2),encoding="utf-8")
    return artifacts
