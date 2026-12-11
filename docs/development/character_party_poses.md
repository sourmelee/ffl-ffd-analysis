# Character Workshop party pose alignment

[Character Workshop](character_workshop.md) · [Semantic components](character_components.md)

Open **Graphics → Character Workshop → Party poses**. The window opens
`local/character_party_pose_coverage.json` when present. Filter looks by
chapter, member, entry, palette or job, then choose an animation key.
The four previews show the Mobile pose at 2×, the aligned Android pose,
the overlay, and pixel differences. Pink means Mobile only, blue means
Android only, gold means visible on both sides with different RGBA, and
green means exact visible RGBA agreement.

Choose a ranked offset or adjust **Android X** and **Android Y** in
comparison pixels. Positive X moves Android right and positive Y moves
it down. **Native origin** restores the original placement. **Next pending
key** advances within the current look. Save an accept, reject or
needs-changes decision with a reviewer name and rationale. Decisions
are new files in `local/party_pose_reviews/` by default. **Review folder…**
and **Reload decisions** can use a different local folder. Accepting an
offset records a human pose comparison; it does not verify a recipe or
approve target and donor component masks. Conflicting decisions are
shown and excluded from accepted coverage.

## Run and interpret the ranking

From `Python/`:

```sh
python tools/character_poses.py --census local/character_workshop_native_census_2026-12-11.json --out local/character_party_pose_coverage.json
python tools/character_poses.py --census local/character_workshop_native_census_2026-12-11.json --out local/party_poses_reviewed.json
```

The second command reads saved decisions and writes a new report. Open
that report to inspect the rerun in FFOracle. Use `--source` to select
Mobile scratchpads by basename, `--android` for a particular Android
source when the census has more than one, and `--reviews` to override
the review folder. The default `--radius 4 --limit 3` searches a square
of integer translations around native placement and returns up to three
offsets for each key. The reviewer can enter offsets up to 24 pixels in
either direction even outside the search radius.

The report pairs source-local party identities by member ID and matching
name, and additionally checks job ID and name for job looks. It uses
declared model and palette references. It does not substitute palette 0
when the named palette is absent. Field comparisons use the documented
record 1 walk template on the supported field atlas sizes. Battle and job
comparisons use matching bank-0 records and animation key ordinals when
both key counts agree. Android texture coordinates are in engine order.
The renderer accepts integral slot-0 sprite parts with verified orientation
handling. Blank poses, unsupported geometry, missing palettes and
unmatched records are recorded as gaps.

For each comparable pose, the JSON retains its source and record hashes,
animation and key, native-origin score, ranked scores and any accepted
score. Ranking maximizes silhouette overlap, then exact RGBA agreement,
then prefers smaller translations. The denominator is all visible Mobile
pixels on the 2× grid. Pixels outside the overlap still count against
coverage. Exact poses require equal visible RGBA with no unmatched pixel
on either side. Summed percentages are weighted by visible Mobile pixels
and include repeated native keys as separate observations. These are
software pose-preview measurements. Rendered frames remain in the view
and the study writes JSON evidence only. Existing approved recipes are
used to exclude already covered occurrences and are unchanged by this
workflow.

## Local results, 2026-12-11

The study used the six local Mobile scratchpads and the census of
`Android/proper_obb`. It considered 494 distinct Mobile party sheet
occurrences after exclusions for existing matches or recipe references.
It paired 414 occurrences in 486 member/context looks. It recorded 91
unpaired looks: 75 missing the named Android palette sheet, ten without a
matching member or job identity, and six with different native record IDs.

| Context | Comparable keys | Native overlap | Ranked overlap | Ranked exact RGBA |
| --- | ---: | ---: | ---: | ---: |
| Field | 6,540 | 78.06% | 79.21% | 11.64% |
| Own battle | 1,708 | 76.02% | 77.70% | 11.55% |
| Job battle | 7,392 | 74.33% | 76.36% | 8.97% |

Another 1,098 key rows had a gap: 938 Android-only animation keys, 86
keys with differing animation key counts, and 74 blank platform poses.
All 15,640 comparable keys were pending, and zero matched every visible
pixel. For example, Chapter 1 `chpk` 13 palette 0, own battle animation
0 key 0, improved from 787 to 790 overlapping pixels out of 1,048 at
offset (+1, +1). Of those, 136 matched exact RGBA.

The coverage report is approximately 15.2 MB and the run took about 15
seconds. The view displayed four previews for a local key in each of the
three contexts. The separate review-gated component ranker produced zero
composites from the same census because no mask decisions were available.
A synthetic test saved a human pose offset and verified that a rerun used
that accepted offset independently of the automatic ranking.
