"""Field correction snapshots and their reviewed catalog entries."""
from hashlib import sha256
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from PIL import Image

from ffd.ports.android import AndroidBase, decode_container, decode_icp_engine
from ffd.ports.approved import approved_catalog, bind_source
from ffd.ports.build import plan
from ffd.ports.convert import convert_item
from ffd.ports.model import load_portset, target_stem
from ffd.ports.sources import MobileSources
from ffd.recreation import field_repairs as repairs
from ffd.recreation.remaster import native_source, pixels
from ffd.recreation.review_loop import outputs
from tools import ports

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "data/drafts/field_repairs.json"
ALT = ROOT / "data/drafts/field_repairs_alternate.json"
OBB = ROOT.parent / "Android/main.obb"
SP = ROOT.parent / "Mobile/Scratchpads"
CHAPTERS = {"Chapter 1": "Chapter1", "Chapter 3": "Chapter3", "Chapter 4": "Chapter4",
            "Postgame": "ChapterGladiatorHall"}
INDIVIDUAL = ([f"131_{i}" for i in range(4)] + ["99_1"] +
              [f"{i}_0" for i in (165, 166, 167, 168, 171, 183, 189, 196, 197, 219)])
GROUPS = [f"{i}_0" for i in (64, 65, 85, 92, 93, 94, 99, 138, 151, 200)]
PROMOTED = {"fldchr" + stem for stem in GROUPS + ["99_1", "165_0", "166_0", "196_0", "219_0"]}


class CorrectionTests(unittest.TestCase):
    def test_isolated_review_sets(self):
        main, alt = load_portset(MAIN), load_portset(ALT)
        self.assertCountEqual(map(target_stem, main.items), ["fldchr" + s for s in INDIVIDUAL + GROUPS])
        self.assertEqual(list(map(target_stem, alt.items)), ["fldchr94_0"])
        items = main.items + alt.items
        self.assertEqual(len({i.id for i in items}), 26)
        self.assertEqual([i.source["slot"] for i in items if target_stem(i) == "fldchr94_0"],
                         ["Chapter 1", "Chapter 3"])
        protected = set()
        for item in approved_catalog().items:
            if item.enabled and "field_repair" not in item.source:
                protected.update(outputs(item))
        for ps in (main, alt):
            self.assertEqual(ps.problems(), [])
            result = plan(ps, MobileSources({}), AndroidBase(), strict=True)
            self.assertFalse(result.raw or result.proper or result.errors)
            self.assertFalse(ps.sources)
            for item in ps.items:
                self.assertFalse(item.enabled)
                self.assertEqual(outputs(item), {target_stem(item)})
                self.assertTrue(outputs(item).isdisjoint(protected))
                self.assertEqual(item.source["repair_target"], target_stem(item))
                self.assertIsNone(native_source(item))
                self.assertTrue(item.note)

    def test_promoted_entries_match_the_reviewed_recipes(self):
        main, alt = load_portset(MAIN), load_portset(ALT)
        drafts = {target_stem(i): i for i in main.items + alt.items}
        approved = [i for i in approved_catalog().items if "field_repair" in i.source]
        self.assertCountEqual(map(target_stem, approved), PROMOTED)
        for item in approved:
            with self.subTest(item=item.id):
                draft = drafts[target_stem(item)]
                label = draft.source["slot"]
                self.assertTrue(item.enabled)
                self.assertEqual(item.id, draft.id)
                self.assertEqual(item.kind, draft.kind)
                self.assertEqual(item.target, draft.target)
                self.assertEqual(item.options, draft.options)
                self.assertEqual(item.source, dict(draft.source, slot=CHAPTERS[label]))
                sources = MobileSources({label: {"boot_data.dat": b"test"}})
                ctx = {"sp_paths": {label: CHAPTERS[label] + ".sp"}}
                self.assertEqual(bind_source(item, sources, ctx).source, draft.source)

    def test_composite_cannot_auto_confirm_its_donor(self):
        item = load_portset(MAIN).items[0]
        item.source = dict(slot="Chapter 1", pack="chpk.dat", entry=87, palette=0)
        self.assertEqual(native_source(item), ("Chapter 1", 87, 0))
        item.source["field_effect"] = "composite"
        self.assertIsNone(native_source(item))

    def test_folder_accepts_workbench_label_without_overriding_explicit_sources(self):
        ps = load_portset(MAIN)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ChapterGladiatorHall.sp"
            path.touch()
            args = SimpleNamespace(sp_dir=folder, sp=[])
            self.assertEqual(ports._sp_paths(args), {path.stem: str(path)})
            self.assertEqual(ports._sp_paths(args, ps)["Postgame"], str(path))
            args.sp = ["Postgame=another.sp"]
            self.assertEqual(ports._sp_paths(args, ps)["Postgame"], "another.sp")

    def test_folder_accepts_catalog_filename_without_overriding_explicit_sources(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "Chapter3.sp"
            path.touch()
            args = SimpleNamespace(sp_dir=folder, sp=[])
            self.assertEqual(ports._sp_paths(args), {"Chapter 3": str(path)})
            ps = approved_catalog()
            self.assertEqual(ports._sp_paths(args, ps)["Chapter3"], str(path))
            args.sp = ["Chapter3=another.sp"]
            self.assertEqual(ports._sp_paths(args, ps)["Chapter3"], "another.sp")

    def test_guard_target_and_both_archives(self):
        item = load_portset(MAIN).items[0]
        stem = target_stem(item)
        sources = MobileSources({"Postgame": {"boot_data.dat": b"boot"}})
        base = AndroidBase(raw={stem + ".dat": b"image", "field_anm.dat": b"records"})
        with self.assertRaisesRegex(ValueError, "target"):
            repairs.render_repair(item, sources, base, "fldchr198_1")
        with self.assertRaisesRegex(ValueError, stem):
            repairs.render_repair(item, sources, base, stem)
        item.source["android_sha256"] = sha256(b"image").hexdigest()
        with self.assertRaisesRegex(ValueError, "Android field records"):
            repairs.render_repair(item, sources, base, stem)
        item.source["animation_sha256"] = sha256(b"records").hexdigest()
        with self.assertRaisesRegex(ValueError, "Mobile animation records"):
            repairs.render_repair(item, sources, base, stem)

    def test_shared_rectangles_padding_and_retained_art(self):
        original = Image.new("RGBA", (12, 6))
        original.paste("red", (1, 2, 5, 6))
        original.paste("blue", (6, 0, 9, 3))
        donor = Image.new("RGBA", (3, 3))
        donor.paste("yellow", (1, 1, 3, 3))
        frames = [(0, 0, 6, 6)] * 4 + [(6, 0, 6, 6)]
        opts = dict(cells=[(0, 0, 3, 3)], placements=[{"index": 0}, "retain"])
        result = repairs._props(original, donor, {}, frames, opts)
        expected = original.copy()
        expected.paste("yellow", (1, 2, 5, 6))
        self.assertEqual(result.tobytes(), expected.tobytes())
        self.assertEqual(original.getpixel((1, 2)), (255, 0, 0, 255))
        for bad in ([], [{"index": -1}, "retain"], [{"index": 0, "crop": [1, 0, 3, 3]}, "retain"]):
            with self.assertRaises(ValueError):
                repairs._props(original, donor, {}, frames, dict(opts, placements=bad))

    def test_elgo_replaces_only_the_face_on_two_profiles(self):
        costume = Image.new("RGBA", (80, 144), "red")
        face = Image.new("RGBA", costume.size, "blue")
        result = repairs._elgo(costume, face)
        expected = Image.new("RGBA", costume.size)
        expected.paste("red", (0, 96, 16, 144))
        for x in (0, 64):
            expected.paste("red", (x, 72, x + 16, 96))
            expected.paste("blue", (x + 4, 84, x + 9, 87))
        self.assertEqual(result.tobytes(), expected.tobytes())

    @unittest.skipUnless(OBB.is_file() and all((SP / f"{n}.sp").is_file() for n in CHAPTERS.values()),
                         "local main.obb and Chapter 1, 3, 4 and Gladiator Hall scratchpads required")
    def test_retail_replay_preserves_frames_and_logical_sizes(self):
        base = AndroidBase.from_obb(str(OBB))
        sources = MobileSources.from_paths({slot: str(SP / f"{n}.sp") for slot, n in CHAPTERS.items()})
        animation = base.original_raw("field_anm")
        variants = []
        for item in load_portset(MAIN).items + load_portset(ALT).items:
            stem = target_stem(item)
            with self.subTest(item=item.id):
                result = convert_item(item, sources, base)
                original = base.original_image(stem)
                image = decode_container(result.raw)
                self.assertEqual(image.size, original.size)
                self.assertEqual(result.logical, base.meta(stem)["logical"])
                self.assertEqual(result.container, base.meta(stem)["container"])
                self.assertTrue(image.getbbox())
                self.assertEqual(pixels(image)[1], pixels(result.image)[1])
                if result.container == "ICP":
                    engine, logical, _ = decode_icp_engine(result.raw)
                    self.assertEqual(engine.tobytes(), image.tobytes())
                    self.assertEqual(logical, result.logical)
                records = [14, 41] if stem == "fldchr93_0" else [item.options.get("record")]
                for record in records:
                    if record is None:
                        self.assertIn(stem, {"fldchr64_0", "fldchr65_0"})
                        continue
                    for rect in repairs._android_rects(animation, record):
                        self.assertEqual(bool(repairs._crop(image, rect).getbbox()),
                                         bool(repairs._crop(original, rect).getbbox()), (stem, record, rect))
                if stem == "fldchr94_0":
                    variants.append(pixels(image)[1])
                if stem == "fldchr196_0":
                    # Digest of the reviewed Mobile reference outside the two 5x3 patches.
                    masked = result.source_image.copy()
                    for x in (4, 68):
                        masked.paste((0, 0, 0, 0), (x, 84, x + 5, 87))
                    self.assertEqual(pixels(masked)[1],
                                     "141567f614cae9038bc18192e6ebe5a29a0398c90ea0fe9290f91c504d2c4488")
        self.assertEqual(len(set(variants)), 2)
