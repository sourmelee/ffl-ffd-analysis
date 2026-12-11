"""Semantic contrasts, source-bound library identity and review revisions."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image, ImageDraw

from ffd.character_workshop.component_library import ComponentLibrary, build_library, source_frame
from ffd.character_workshop.core import digest, fingerprints, identity
from ffd.character_workshop.custom_composition import CUSTOM_RECIPE, render_custom
from ffd.character_workshop.inventory import load_source
from ffd.character_workshop.semantic import Sample, contrasts


class ComponentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.images = {}
        for character in range(3):
            for job in range(3):
                image = Image.new("RGBA", (12, 6), (199, 100, 50, 0))
                draw = ImageDraw.Draw(image)
                draw.rectangle((0, 0, 3, 3), fill=(20+character, 40, 60, 170))
                draw.rectangle((7, 0, 10, 3), fill=(70, 90+job, 120, 255))
                name = f"fldchr{job}_{character}.png"
                image.save(self.source / name)
                self.images[name] = (image, character, job)
        files, source_hash, _ = load_source(self.source, "android")
        self.samples = []
        for name, (pixels, character, job) in self.images.items():
            prov = {"platform": "android", "namespace": "original", "source": str(self.source),
                    "source_sha256": source_hash, "member": name, "member_sha256": digest(files[name])}
            frame = {"rect": [0, 0, 12, 6], "fingerprints": fingerprints(pixels)}
            self.samples.append(Sample({"id": identity(prov), "provenance": prov}, frame, character, job, 0,
                                       pixels, ("btlanm_sp.dat", 1, 0), ()))
        self.proposals = list(contrasts(self.samples))
        self.document = build_library(self.proposals, [{"path": str(self.source)}])
        self.library = ComponentLibrary(self.document, self.root / "library.json", self.root / "events")

    def test_contrasts_find_separate_original_regions_and_merge_corrobation(self):
        self.assertEqual(self.document["counts"], {"identity": 3, "outfit": 3})
        self.assertEqual(len(self.document["references"]), 9)
        self.assertEqual(self.document, build_library(contrasts(reversed(self.samples)), self.document["sources"]))
        for item, _, state in self.library.search():
            refs = item["occurrences"]
            self.assertEqual(len(refs), 3)
            self.assertTrue(all(len(o["support"]) == 2 and len(o["contrast"]) == 2 for o in refs))
            self.assertEqual(state, "pending")
            _, _, isolated = source_frame(item, self.library.references)
            identity_region = item["family"]["role"] == "identity"
            self.assertEqual(item["mask"]["bounds"], [0, 0, 4, 4] if identity_region else [7, 0, 11, 4])
            self.assertEqual(isolated.getpixel((0, 0))[3], 170 if identity_region else 0)
            self.assertEqual(isolated.getpixel((5, 0))[3], 0)

    def test_binding_survives_unrelated_component_and_supports_explicit_undo(self):
        key = self.document["components"][0]["id"]
        fields = {"name": "Fixture detail", "role": "hair", "subtype": "front",
                  "reviewer": "Fixture reviewer", "note": "The original frame shows the detail"}
        first = self.library.save(key, "accept", **fields)
        self.assertEqual(self.library.status(key), "accept")
        expanded = deepcopy(self.document)
        unrelated = deepcopy(expanded["components"][-1])
        unrelated["id"] = "additional"
        expanded["components"].append(unrelated)
        library = ComponentLibrary(expanded, self.library.path, self.library.decisions)
        self.assertEqual(library.status(key), "accept")
        with self.assertRaisesRegex(ValueError, "history changed"):
            library.save(key, "pending", **fields)
        revision = library.save(key, "pending", previous=[first["id"]], **fields)
        self.assertEqual(library.status(key), "pending")
        self.assertEqual(revision["previous"], [first["id"]])
        self.assertFalse(revision["promotes_recipe"])
        fields["note"] = "Attempt review of stale file"
        (self.source / "fldchr0_0.png").write_bytes(b"edited")
        with self.assertRaisesRegex(ValueError, "source changed"):
            library.save(key, "accept", previous=[revision["id"]], **fields)

    def test_equal_dimensions_do_not_join_different_pose_records(self):
        separate = [replace(sample, pose=("btlanm_sp.dat", 1, index))
                    for index, sample in enumerate(self.samples)]
        self.assertEqual(list(contrasts(separate)), [])

    def test_conflicting_decision_heads_require_explicit_resolution(self):
        key = self.document["components"][0]["id"]
        fields = {"name": "Fixture", "role": "outfit", "subtype": "detail",
                  "reviewer": "Fixture reviewer", "note": "Fixture decision"}
        accepted = self.library.save(key, "accept", **fields)
        higher = {k: v for k, v in accepted.items() if k != "id"}
        higher["decision"] = "reject"
        other = identity(higher)
        (self.library.decisions / f"{other}.json").write_text(json.dumps({"id": other, **higher}), encoding="utf-8")
        self.library.reload()
        self.assertEqual(self.library.status(key), "conflict")
        with self.assertRaisesRegex(ValueError, "history changed"):
            self.library.save(key, "reject", previous=[other], **fields)
        self.library.save(key, "reject", previous=[accepted["id"], other], **fields)
        self.assertEqual(self.library.status(key), "reject")

    def test_tampering_with_support_reference_invalidates_review(self):
        key = self.document["components"][0]["id"]
        self.library.save(key, "accept", name="Fixture", role="clothing", subtype="torso",
                          reviewer="Fixture reviewer", note="Reviewed fixture")
        altered = deepcopy(self.document)
        support = altered["components"][0]["occurrences"][0]["support"][0]
        altered["references"][support]["frame_rect"][0] += 1
        book = ComponentLibrary(altered, self.library.path, self.library.decisions)
        self.assertIn(key, book.invalid_components)
        self.assertEqual(book.status(key), "pending")
        self.assertEqual(book.ignored, 1)


class CompositionTests(unittest.TestCase):
    def test_replay_preserves_duplicate_indices_transparency_and_layer_order(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            indexed = Image.new("P", (3, 1))
            indexed.putpalette([0, 0, 0, 40, 40, 40, 40, 40, 40] + [0]*759)
            indexed.putdata([0, 1, 2])
            indexed.save(root / "custom.png", transparency=bytes([0, 255, 128]))
            Image.new("RGBA", (1, 1), (255, 255, 0, 255)).save(root / "overlay.png")
            sources = {key: {"file": f"{key}.png", "namespace": "custom",
                             "sha256": digest((root / f"{key}.png").read_bytes())}
                       for key in ("custom", "overlay")}
            layers = [{"source": "custom", "crop": [0, 0, 3, 1], "offset": [0, 0], "scale": 2,
                       "mask_runs": [[0, 0, 3]], "index_rgb": {"0": [0, 255, 0], "2": [0, 0, 255]}},
                      {"source": "overlay", "crop": [0, 0, 1, 1], "offset": [4, 0]}]
            recipe = {"schema": CUSTOM_RECIPE, "target": "custom_rgba", "size": [6, 2],
                      "sources": sources, "layers": layers}
            rendered = render_custom(recipe, root)
            self.assertEqual(rendered.getpixel((0, 0)), (0, 0, 0, 0))
            self.assertEqual(rendered.getpixel((2, 0)), (40, 40, 40, 255))
            self.assertEqual(rendered.getpixel((5, 0)), (0, 0, 255, 128))
            self.assertEqual(rendered.getpixel((4, 0)), (255, 255, 0, 255))
            self.assertEqual(rendered.tobytes(), render_custom(deepcopy(recipe), root).tobytes())
            layers[0]["mask_runs"] = [[0, 0, 2]]
            self.assertEqual(render_custom(recipe, root).getpixel((5, 0)), (0, 0, 0, 0))
            sources["overlay"]["namespace"] = "original"
            with self.assertRaisesRegex(ValueError, "custom PNG sources"):
                render_custom(recipe, root)
            sources["overlay"]["namespace"] = "custom"
            (root / "overlay.png").write_bytes(b"edited")
            with self.assertRaisesRegex(ValueError, "source file changed"):
                render_custom(recipe, root)
