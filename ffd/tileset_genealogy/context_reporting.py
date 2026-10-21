"""Map crops and draft review manifests for one-way context assessment."""
import json

from PIL import Image, ImageDraw

from .map_context import _Tiles


def markdown_context_assessment(report):
    summary = report["summary"]
    rows = "\n".join(f"| {key.replace('_',' ')} | {value} |" for key,value in summary.items() if key != "status_counts")
    statuses = "\n".join(f"| {key} | {value} |" for key,value in summary["status_counts"].items())
    return f"""# Independent map-context assessment — milestone 6

This is occurrence-specific review evidence. Saved fuzzy scores, ambiguity,
manual answers, family/map identities and held-out recovery counts are unchanged.

| Metric | Count |
| --- | ---: |
{rows}

| Candidate status | Count |
| --- | ---: |
{statuses}

## Identity and provenance boundary

The saved fuzzy graph was checked against current source artifacts, complete
sheet records, native tile fingerprints and projected Android alternatives.
Binding: `{report['fuzzy_source_binding']['source_binding']}`.

Only explicit map confirmations with exact current record hashes, an independent
identity basis and a review reference can support an assessment. Independence is
a recorded reviewer attestation; software cannot establish the truth of its text.
Fuzzy candidates never select or promote a map. Existing automatic layout matches
remain unconfirmed review material even when their content score is strong.

Fresh map layers, slots, requested/resolved variants, attribute bounds and animation
knowledge determine the actual occurrence pairs. Unknown/animated base cells do
not provide static support. A placement supporting one cell does not select every
member of its artwork class. Original tie, omission and manual-conflict flags stay
intact. Neighbourhood counts use other exact/palette/manual drawings, never fuzzy
self-confirmation. Duplicate hashed-map coordinates are counted once.

Absent placement is unobserved, not rejection. An aligned different cell is an
alternative at those coordinates, not global proof against the fuzzy drawing.
Direct Mobile-to-Mobile triangulation is not assessed. Android pixels retain
Android-derived provenance; no coordinate observation establishes historical
identity, exact recovery, converter permission or a donor plan.

## Review material

Optional map crops and native cell previews expose the actual aligned positions.
Draft confirmations are emitted with `confirmed: false` and
`independent_of_tile_matching: false`. They require independent review, source
hashes and a written reference before use. Matching a fuzzy proposal is not that
independent evidence. Missing confirmations leave candidates explicitly unassessed.

Warnings: {len(report['warnings'])}. Full native occurrences, coordinate counts,
digests, samples, map hashes and manual evidence remain in JSON.
"""


def _text(value, limit=140):
    return str(value).encode("ascii","backslashreplace").decode("ascii")[:limit]


def write_context_reviews(report, corpus, directory, limit=8):
    directory.mkdir(parents=True,exist_ok=True)
    proposals = sorted(report["map_review_proposals"],key=lambda p:(-p["matching_fuzzy_candidates"],p["id"]))
    (directory/"independent-map-review-proposals.json").write_text(json.dumps({
        "comment":"Draft review proposals, never human confirmations. Identity needs independent evidence.",
        "pairs":proposals},indent=2,ensure_ascii=False),encoding="utf-8")
    resolver = _Tiles(corpus)
    tiles, sheets = {t.id:t for t in corpus.tiles}, {s.id:s for s in corpus.sheets}
    observations = {o["id"]:o for o in report["occurrence_observations"]}
    pairs = {p["id"]:p for p in report["confirmed_map_pairs"]+report["map_review_proposals"]}
    refs, crops = {}, {}

    def native(tid):
        tile, sheet = tiles[tid], sheets[tiles[tid].sheet_id]
        image = corpus.images.get(sheet.id)
        if image is None:
            return None
        x,y = tile.column*sheet.cell_width,tile.row*sheet.cell_height
        return image.crop((x,y,x+sheet.cell_width,y+sheet.cell_height))

    def map_crop(m, layer, x, y):
        width, height = min(18,m.width),min(12,m.height)
        x0,y0 = min(max(x-width//2,0),m.width-width),min(max(y-height//2,0),m.height-height)
        image = Image.new("RGB",(width*16,height*16),"#14191f")
        draw = ImageDraw.Draw(image)
        for row in range(height):
            for col in range(width):
                word = m.layers[layer][(y0+row)*m.width+x0+col]
                key = m.id,word
                if key not in refs:
                    refs[key] = resolver.ref(m,word)
                ref = refs[key]
                if ref is None:
                    draw.rectangle((col*16,row*16,col*16+15,row*16+15),fill="#654653")
                    continue
                tid = ref["tile"].id
                if tid not in crops:
                    tile_image = native(tid)
                    crops[tid] = tile_image.resize((16,16),Image.Resampling.NEAREST) if tile_image else None
                if crops[tid] is not None:
                    image.paste(crops[tid],(col*16,row*16),crops[tid])
        draw.rectangle(((x-x0)*16,(y-y0)*16,(x-x0)*16+15,(y-y0)*16+15),outline="#ffd15b",width=2)
        return image,(x0,y0,width,height)

    ranked = []
    for assessment in report["candidate_assessments"]:
        choices = assessment["confirmed_support"] or assessment["confirmed_alternatives"] or assessment["confirmed_unverified"] or assessment["unconfirmed_matches"]
        if not choices:
            continue
        observation = sorted((observations[k] for k in choices),key=lambda o:(-o["unique_coordinate_count"],o["id"]))[0]
        ranked.append((assessment,observation))
    ranked.sort(key=lambda row:(not bool(row[0]["confirmed_support"]),
        not row[0]["manual_assessment"]["manual_conflict"],-row[1]["unique_coordinate_count"],row[0]["source_candidate"]))
    artifacts = []
    for assessment,obs in ranked[:limit]:
        sample = obs["samples"][0]
        pair = pairs[sample["map_pair"]]
        a,b = corpus.map_data[pair["mobile"]],corpus.map_data[pair["android"]]
        canvas = Image.new("RGB",(960,770),"#20252d")
        draw = ImageDraw.Draw(canvas)
        independent = obs["basis"] == "INDEPENDENT_CONFIRMED"
        draw.text((12,10),"ATTESTED MAP IDENTITY / tile review only" if independent else
            "UNCONFIRMED MAP IDENTITY / coordinate coincidence only",fill="#ffcc88")
        draw.text((12,32),_text(assessment["status"]),fill="white")
        draw.text((12,52),f"Original score {assessment['candidate_score']:.6f}; confidence {assessment['candidate_confidence']} unchanged",fill="white")
        draw.text((12,72),"No historical identity, ambiguity resolution, recovery or mapping change",fill="#aabbcc")
        draw.text((12,100),_text(a.id),fill="white")
        draw.text((492,100),_text(b.id,76),fill="white")
        for col,m,layer in ((0,a,sample["mobile_layer"]),(1,b,sample["android_layer"])):
            crop,window = map_crop(m,layer,sample["x"],sample["y"])
            left = 12+col*480
            canvas.paste(crop,(left,146))
            draw.text((left,120),f"Layer {layer}, crop {window}; highlighted ({sample['x']},{sample['y']})",fill="#aabbcc")
        draw.text((12,360),"Map preview: 16 pixels per cell; Android preview scaled. Pink = missing reference.",fill="#aabbcc")
        preview = [(obs["source"],"Observed Mobile member"),
                   (assessment["destination_occurrences"][0],f"Proposed preview 1 of {len(assessment['destination_occurrences'])}"),
                   (obs["destination"],"Observed Android member")]
        for col,(tid,label) in enumerate(preview):
            left,top = 12+col*320,400
            draw.text((left,top),label,fill="white")
            image = native(tid)
            if image is not None:
                crop = image.resize((128,128),Image.Resampling.NEAREST)
                canvas.paste(crop,(left,top+24),crop)
            draw.text((left,top+162),_text(tid,49),fill="#aabbcc")
            draw.text((left,top+180),_text(tid[49:],49),fill="#aabbcc")
        draw.text((12,620),f"{obs['unique_coordinate_count']} unique / {obs['raw_coordinate_count']} raw coordinates; {obs['distinct_hashed_map_pairs']} hashed map pairs",fill="white")
        draw.text((12,642),f"Base cells static: {obs['static']}; original identity: {assessment['occurrence_identity']}",fill="#aabbcc")
        draw.text((12,664),"Manual disagreement retained" if assessment["manual_assessment"]["manual_conflict"] else "All source/destination alternatives retained in JSON",fill="#ffcc88")
        draw.text((12,686),"Independent reference: "+_text(pair.get("review_reference") or "NONE - draft only",120),fill="#aabbcc")
        draw.text((12,708),"Provenance if used: "+assessment["provenance_if_used"],fill="#aabbcc")
        name = "context-review-"+assessment["source_candidate"].rsplit("/",1)[-1][:12]+".png"
        canvas.save(directory/name)
        artifacts.append({"file":name,"source_candidate":assessment["source_candidate"],"observation":obs["id"],
            "map_pair":sample["map_pair"],"independent_confirmed_map":independent,"status":assessment["status"]})
    (directory/"index.json").write_text(json.dumps(artifacts,indent=2),encoding="utf-8")
    return artifacts
