"""Preservation boundaries, evidence semantics and source-bound human review."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import contextlib
import io

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from ffd.character_workshop.core import analyze_sheet, build_report, fingerprints, review_candidate, validate_review
from ffd.character_workshop.inventory import collect
from tools.character_workshop import main
from test_character_recolor import duplicate_ic, pack_ic


def provenance(**kw):
    return dict(source="test.sp", source_sha256="a"*64, member="chpk.dat",
                member_sha256="b"*64, platform="mobile", namespace="original", **kw)


class WorkshopTests(unittest.TestCase):
    def test_partition_is_bijective_alpha_sensitive_and_hidden_rgb_ignored(self):
        a = Image.new("RGBA", (3, 1))
        a.putdata([(1, 2, 3, 0), (10, 20, 30, 255), (40, 50, 60, 128)])
        b = Image.new("RGBA", (3, 1))
        b.putdata([(99, 99, 99, 0), (80, 90, 100, 255), (70, 60, 50, 128)])
        fa, fb = fingerprints(a), fingerprints(b)
        self.assertEqual(fa["palette_partition"], fb["palette_partition"])
        self.assertNotEqual(fa["exact"], fb["exact"])
        b.putpixel((0, 0), (1, 2, 3, 0))
        self.assertEqual(fingerprints(b), fb)
        b.putpixel((2, 0), (70, 60, 50, 255))
        self.assertNotEqual(fingerprints(b)["palette_partition"], fb["palette_partition"])
        c = Image.new("RGBA", (3, 1))
        c.putdata([(0, 0, 0, 0), (2, 3, 4, 255), (2, 3, 4, 255)])
        b.putpixel((2, 0), (70, 60, 50, 255))
        self.assertNotEqual(fingerprints(b)["palette_partition"], fingerprints(c)["palette_partition"])

    def test_indices_with_duplicate_colors_retained(self):
        a = Image.new("P", (2, 1))
        a.putpalette([0, 0, 0, 20, 30, 40, 20, 30, 40] + [0]*759)
        a.putdata([1, 2])
        a.info["transparency"] = 0
        row = analyze_sheet(a, provenance())
        b = a.copy()
        b.putdata([1, 1])
        other = analyze_sheet(b, provenance(entry=1))
        self.assertEqual(row["fingerprints"], other["fingerprints"])
        self.assertNotEqual(row["indexed"]["indices_sha256"], other["indexed"]["indices_sha256"])
        self.assertEqual(row["indexed"]["palette_rgb"], a.getpalette())

    def test_frame_masks_review_and_stale_binding(self):
        im = Image.new("RGBA", (4, 2))
        for xy in ((0, 0), (1, 0), (3, 1)):
            im.putpixel(xy, (10, 20, 30, 255))
        self.assertEqual(analyze_sheet(im, provenance())["candidates"], [])
        row = analyze_sheet(im, provenance(), frames=[[0, 0, 4, 2]], layout_evidence="test grid")
        self.assertEqual([r["pixel_count"] for r in row["candidates"]], [2, 1])
        self.assertEqual(row["candidates"][0]["mask_runs"], [[0, 0, 2]])
        report = build_report([row])
        before = copy.deepcopy(report)
        review = review_candidate(report, row["candidates"][0]["id"], "accept", "human", "visible region only")
        self.assertEqual(report, before)
        self.assertFalse(review["promotes_recipe"])
        self.assertTrue(validate_review(report, review))
        report["assets"][0]["candidates"][0]["bounds"] = [0, 0, 1, 1]
        changed = review_candidate(report, row["candidates"][0]["id"], "accept", "human", "updated")
        self.assertNotEqual(review["report_sha256"], changed["report_sha256"])
        with self.assertRaises(ValueError):
            validate_review(report, review)
        for rect in ([0, 0, 5, 2], [0, 0, 0, 2], [False, 0, 2, 2]):
            with self.assertRaises(ValueError):
                analyze_sheet(im, provenance(), frames=[rect], layout_evidence="test")
        with self.assertRaises(ValueError):
            review_candidate(before, "missing", "accept", "human", "test")
        with self.assertRaises(ValueError):
            review_candidate(before, row["candidates"][0]["id"], "accept", "", "")

    def test_namespaces_determinism_and_no_cross_custom_groups(self):
        im = Image.new("RGBA", (2, 2), "red")
        a = analyze_sheet(im, provenance(entry=1))
        b = analyze_sheet(im, provenance(entry=2))
        prov = provenance(entry=3)
        prov.update(namespace="custom", platform="custom")
        c = analyze_sheet(im, prov)
        report = build_report([a, b, c])
        self.assertEqual(report, build_report([c, b, a]))
        self.assertEqual(report["groups"]["exact"][0]["assets"], sorted([a["id"], b["id"]]))
        with self.assertRaises(ValueError):
            build_report([a, a])

    def test_adapters_missing_corrupt_and_original_bytes_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mobile, android = root/"mobile", root/"android"
            mobile.mkdir()
            android.mkdir()
            pack = pack_ic(duplicate_ic())
            (mobile/"chpk.dat").write_bytes(pack)
            Image.new("RGBA", (2, 2), "blue").save(android/"fldchr1_0.png")
            (android/"fldchr2_0.dat").write_bytes(b"corrupt")
            report = collect([mobile, root/"absent.sp"], [android])
            self.assertEqual(report["counts"]["assets"], 2)
            self.assertEqual(len(report["warnings"]), 2)
            self.assertEqual((mobile/"chpk.dat").read_bytes(), pack)
            self.assertEqual(report, collect([mobile, root/"absent.sp"], [android]))
            a = next(a for a in report["assets"] if a["provenance"]["platform"] == "mobile")
            layouts = {a["id"]: {"frames": [[0, 0, 8, 8]], "evidence": "test fixture"}}
            with_layout = collect([mobile], layouts=layouts)
            self.assertGreater(with_layout["counts"]["candidates"], 0)
            out = root/"census.json"
            self.assertEqual(main(["census", "--mobile", str(mobile), "--out", str(out)]), 0)
            saved = out.read_bytes()
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                main(["census", "--mobile", str(mobile), "--out", str(out)])
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                main(["census", "--mobile", str(mobile), "--out", str(mobile/"new.json")])
            self.assertEqual(out.read_bytes(), saved)

    def test_raw_obb_adapter_and_custom_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            obb = root/"version.obb"
            obb.write_bytes(b"mock original container")
            image = Image.new("RGBA", (2, 2), "red")
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            with patch("ffd.character_workshop.inventory.load_obb_as_dict",
                       return_value={"fldchr1_0.dat": b"INP\x01"+buffer.getvalue()}) as load:
                result = collect(android=[obb])
                load.assert_called_once_with(str(obb.resolve()), mode="raw")
            self.assertEqual(result["counts"]["assets"], 1)
            custom = root/"custom"
            custom.mkdir()
            image.save(custom/"hair.png")
            result = collect(custom=[custom])
            self.assertEqual(result["assets"][0]["classification"], "custom")
            self.assertEqual(result["assets"][0]["provenance"]["namespace"], "custom")

    def test_component_grouping_retains_occurrences_without_approval(self):
        image = Image.new("RGBA", (2, 2), "red")
        rows = [analyze_sheet(image, provenance(entry=e), frames=[[0, 0, 2, 2]],
                             layout_evidence="test") for e in (1, 2)]
        report = build_report(rows)
        group = report["component_groups"]["exact"][0]
        self.assertEqual(len(group["candidates"]), 2)
        self.assertEqual(group["status"], "evidence_only")
        self.assertTrue(all(c["status"] == "pending" for row in rows for c in row["candidates"]))


if __name__ == "__main__":
    unittest.main()
