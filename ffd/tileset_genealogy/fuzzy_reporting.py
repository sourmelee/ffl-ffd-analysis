"""Human-readable fuzzy evidence with original native crops, never generated art."""
import json

from PIL import Image, ImageDraw


def markdown_fuzzy(report):
    metrics = "\n".join(f"| {k.replace('_',' ')} | {v} |" for k,v in report["summary"].items())
    return f"""# Tileset redraw review — milestone 5

This is approximate similarity evidence, not historical identity or a recovery
plan. Families, exact canonical tiles, maps, manual mappings and held-out donor
coverage remain unchanged. Every candidate requires review.

| Metric | Count |
| --- | ---: |
{metrics}

## Method and limits

First omit source drawings with exact or palette-topology counterparts in other
Mobile chapters. Finish the Mobile fuzzy pass before creating Android candidates.
Native 16px Mobile artwork is compared independently of cell position. Android
32px cells are explicitly projected to 16px using nearest-neighbour sampling;
their original occurrences and Android provenance remain visible.

The descriptor uses local colour boundaries, exact alpha samples, normalized
luminance and absolute gradients. It avoids unstable first-seen colour labels
for fuzzy distance. Almost-empty or almost-all-different boundary fields cannot
supply the structure score. The score is the larger of the eligible structural
and visual scores; components and route are recorded on each edge. It is not a
probability. Threshold {report['policy']['min_score']}; alpha similarity must be at
least {report['policy']['min_alpha_similarity']}.

Eight signature bands retrieve candidates before detailed scoring. Broad postings
are skipped in full and counted; no arbitrary first-N bucket slice is compared.
Retrieval is approximate. A missing proposal does not establish uniqueness or
absence of related art. Candidate display limits and omitted alternatives are
explicit. Scores within {report['policy']['tie_margin']} remain ambiguous; duplicate
cell occurrences remain alternatives rather than being paired by position.

## Preservation and manual evidence

Human family, variant and saved cell-remap disagreements are retained. Flips and
remote-source recipes remain unassessed transformations. Force-Android records
remain Android material. Saved remaps are tested separately where assessable,
including threshold misses; a weak automated score never replaces the manual
answer. Numeric MC fallback supplies no family support.

Fuzzy Mobile revisions retain genuine Mobile source origin, but a different
drawing is not exact target recovery: reconstruction grade remains UNKNOWN.
Every Android candidate remains ANDROID_DERIVED if used, including projected
pixel/shape matches. No approximate candidate changes leave-one-out recovery
numbers, map confirmations, converter recipes, palettes or chapter files.

Warnings: {len(report['warnings'])}. Full scores, search diagnostics, native
occurrences and manual seed assessments are in the JSON report.
"""


def write_fuzzy_reviews(report, corpus, directory, limit=8):
    directory.mkdir(parents=True, exist_ok=True)
    sheets = {s.id:s for s in corpus.sheets}
    tiles = {t.id:t for t in corpus.tiles}
    queries = {q["id"]:q for q in report["unresolved_queries"]}
    ordered = sorted(report["fuzzy_candidates"], key=lambda c:(
        not c["manual_assessment"]["manual_conflict"], not c["ambiguous_rank"], -c["score"], c["id"]))
    artifacts = []
    for offset in range(0, min(len(ordered), limit*6), 6):
        selected = ordered[offset:offset+6]
        canvas = Image.new("RGB", (900, 80+185*len(selected)), "#20252d")
        draw = ImageDraw.Draw(canvas)
        draw.text((12,10), "UNCONFIRMED redraw candidates / original Mobile -> original destination", fill="#ffcc88")
        draw.text((12,30), "Similarity scores are not historical probabilities; all alternatives remain in JSON", fill="white")
        draw.text((12,50), "No pixels, mappings, families or reconstruction coverage changed", fill="#aabbcc")
        for row, candidate in enumerate(selected):
            source = queries[candidate["source_query"]]["source_occurrences"]
            for col, occurrences in enumerate((source, candidate["destination_occurrences"])):
                tile = tiles[occurrences[0]]
                sheet = sheets[tile.sheet_id]
                image = corpus.images.get(sheet.id)
                left, top = 12+col*450, 80+row*185
                label = tile.id.encode("ascii","backslashreplace").decode("ascii")
                draw.text((left,top), label[-70:], fill="white")
                if image is not None:
                    x,y = tile.column*sheet.cell_width, tile.row*sheet.cell_height
                    crop = image.crop((x,y,x+sheet.cell_width,y+sheet.cell_height)).resize((128,128),Image.Resampling.NEAREST)
                    canvas.paste(crop,(left,top+22),crop)
                draw.text((left+138,top+25), f"{candidate['method']} / {candidate['score']:.6f}", fill="white")
                draw.text((left+138,top+43), candidate["confidence"]+" / "+candidate["occurrence_identity"], fill="#aabbcc")
                draw.text((left+138,top+61), f"Preview 1 of {len(occurrences)} native occurrences", fill="#aabbcc")
                draw.text((left+138,top+79), candidate["score_components"]["route"], fill="#aabbcc")
                draw.text((left+138,top+97), candidate["provenance_if_used"], fill="#aabbcc")
                if candidate["manual_assessment"]["manual_conflict"]:
                    draw.text((left+138,top+115), "MANUAL DISAGREEMENT RETAINED", fill="#ffcc88")
        name = f"fuzzy-review-{offset//6:03d}.png"
        canvas.save(directory/name)
        artifacts.append({"file":name, "kind":"unconfirmed_fuzzy_review", "candidates":[c["id"] for c in selected]})
    (directory/"index.json").write_text(json.dumps(artifacts,indent=2),encoding="utf-8")
    return artifacts
