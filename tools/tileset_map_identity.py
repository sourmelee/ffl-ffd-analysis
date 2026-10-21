"""Audit a proposed Mobile/Android map pair using independent events and connections.

Builds a source-bound review dossier and an unconfirmed manifest draft. It does
not compare tile artwork, approve map pairs, or modify correspondence files.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ffd.containers import load_zip_container, parse_sp
from ffd.tileset_genealogy.event_identity import (
    EventCorpus, audit_event_pair, capture_android_events, capture_mobile_events,
    digest, markdown_event_identity,
)
from ffd.tileset_genealogy.inventory import source_metadata
from ffd.tileset_genealogy.reporting import json_text
from tools.tileset_genealogy import _new_output


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sp-dir", type=Path, help="Any available Mobile scratchpads")
    p.add_argument("--sp", action="append", default=[], type=Path, help="Explicit scratchpad, repeatable")
    p.add_argument("--obb", required=True, type=Path, help="Android OBB or decoded asset folder")
    p.add_argument("--mobile", required=True, help="Full Mobile map occurrence ID")
    p.add_argument("--android", required=True, help="Full Android map occurrence ID")
    p.add_argument("--out", required=True, type=Path, help="New event-identity JSON dossier")
    p.add_argument("--summary", type=Path, help="New Markdown summary, defaults beside JSON")
    p.add_argument("--draft", type=Path, help="New unconfirmed map-pair draft, defaults beside JSON")
    return p


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    try:
        paths = list(args.sp)
        if args.sp_dir:
            if not args.sp_dir.is_dir():
                raise ValueError("Scratchpad folder does not exist")
            paths.extend(sorted(args.sp_dir.glob("*.sp")))
        paths = sorted({path.resolve() for path in paths})
        if not paths:
            raise ValueError("Supply at least one available Mobile scratchpad")
        if len({path.stem for path in paths}) != len(paths):
            raise ValueError("Distinct scratchpads have duplicate chapter filename identities")
        if not args.obb.exists():
            raise ValueError("Android collection does not exist")
        inputs = paths + [args.obb] + ([args.sp_dir] if args.sp_dir else [])
        out = _new_output(args.out, inputs)
        summary = _new_output(args.summary or out.with_suffix(".md"), inputs)
        draft = _new_output(args.draft or out.with_name(out.stem + "-draft-map-pairs.json"), inputs)
        outputs = (out, summary, draft)
        if any(a == b or a in b.parents or b in a.parents
               for i, a in enumerate(outputs) for b in outputs[i+1:]):
            raise ValueError("Dossier, summary and draft must be distinct files")
        corpus = EventCorpus()
        for path in paths:
            corpus.sources.append({**source_metadata(path), "role": "mobile", "chapter": path.stem})
            capture_mobile_events(corpus, parse_sp(path), path.stem)
        corpus.sources.append({**source_metadata(args.obb), "role": "android"})
        files = load_zip_container(args.obb)
        # Directory inputs have no collection digest: hash the consumed index
        # and map-pack blobs explicitly. These are also useful OBB member refs.
        for name, blob in sorted(files.items()):
            if name.startswith("mpk") and name.endswith(".dat"):
                corpus.sources.append({"role": "android_event_member", "collection": str(args.obb.resolve()),
                    "member": name, "size_bytes": len(blob), "sha256": digest(blob)})
        capture_android_events(corpus, files)
        report = audit_event_pair(corpus, args.mobile, args.android)
        pair = report["selected_pair"]
        unconfirmed = {"pairs": [{"mobile": args.mobile, "android": args.android,
            "mobile_sha256": pair["mobile"]["raw_sha256"],
            "android_sha256": pair["android"]["raw_sha256"], "layers": [],
            "confirmed": False, "independent_of_tile_matching": False,
            "identity_basis": "", "review_reference": "", "evidence": ""}],
            "comment": "Unconfirmed event dossier draft. Independent written review and layer alignment are required."}
        for path in outputs:
            path.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json_text(report), encoding="utf-8")
        summary.write_text(markdown_event_identity(report), encoding="utf-8")
        draft.write_text(json_text(unconfirmed), encoding="utf-8")
        print(json_text(report["summary"]), end="")
        print(f"Status: {report['status']}\nDossier: {out}\nSummary: {summary}\nUnconfirmed draft: {draft}")
        return 0
    except (OSError, ValueError, KeyError, IndexError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
