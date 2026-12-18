"""M5: verdicts -> accepted recipes, fix queue, rejections and catalog promotion."""
import json
import tempfile
import unittest
from pathlib import Path

from ffd.ports.model import PortItem, PortSet, load_portset, save_portset
from ffd.recreation import review_loop as L


def item(rid, stem, enabled=False, note="draft"):
    return PortItem(kind="picture", source={"slot": "Chapter 1", "pack": "img_etc.dat", "entry": 1, "palette": 0},
                    target={"mode": "replace", "stem": stem}, options={}, enabled=enabled, note=note, id=rid)


def verdict(asset, rid, decision, **extra):
    return {"asset": asset, "candidate": f"recipe-{rid}", "recipe": rid, "decision": decision, "file": "f.json", **extra}


class ReviewLoopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.drafts_path = self.dir / "g4_picture.json"
        save_portset(PortSet([item("a", "efcimg1_0_0"), item("b", "efcimg1_1_0"), item("c", "efcimg1_2_0"),
                              item("d", "efcimg1_2_0")]), self.drafts_path)
        self.catalog_path = self.dir / "approved.json"
        save_portset(PortSet([item("old", "efcimg1_0_0", enabled=True, note="approved earlier")]), self.catalog_path)

    def tearDown(self):
        self.tmp.cleanup()

    def result(self, rows):
        verdicts = {(r["asset"], r["candidate"]): r for r in rows}
        return L.apply(verdicts, L.load_drafts([self.drafts_path]), load_portset(self.catalog_path))

    def test_sorting(self):
        r = self.result([verdict("efcimg1_0_0", "a", "confirm", instructions="looks right"),
                         verdict("efcimg1_1_0", "b", "revise", instructions="too dark", directions=[{"x": 1}]),
                         verdict("efcimg1_9_0", "zz", "keep-android"),
                         verdict("efcimg1_2_0", "c", "confirm"), verdict("efcimg1_2_0", "d", "confirm"),
                         verdict("efcimg1_5_0", "missing", "confirm"), verdict("efcimg1_6_0", "a", "")])
        self.assertEqual(list(r["accepted"]), ["efcimg1_0_0"])
        acc = r["accepted"]["efcimg1_0_0"]
        self.assertTrue(acc["item"].enabled)
        self.assertIn("looks right", acc["item"].note)
        self.assertEqual(acc["replaces"], ["old"])
        self.assertEqual(len(r["fixes"]), 1)
        self.assertFalse(r["fixes"][0]["item"].enabled)
        self.assertIn("too dark", r["fixes"][0]["item"].note)
        self.assertEqual(set(r["rejected"]), {"efcimg1_9_0"})
        self.assertEqual([c["asset"] for c in r["conflicts"]], ["efcimg1_2_0"])
        self.assertEqual([u["asset"] for u in r["unmatched"]], ["efcimg1_5_0"])

    def test_write_and_promote(self):
        r = self.result([verdict("efcimg1_0_0", "a", "confirm"), verdict("efcimg1_9_0", "zz", "keep-android")])
        state = self.dir / "state.json"
        L.write(r, state=state, accepted=self.dir / "accepted.json", fixes=self.dir / "fixes.json")
        self.assertEqual(L.rejected_targets(state), {"efcimg1_9_0"})
        self.assertEqual([i.id for i in load_portset(self.dir / "accepted.json").items], ["a"])
        self.assertFalse(load_portset(self.dir / "accepted.json").items[0].enabled)
        before = self.catalog_path.read_bytes()
        r["accepted"]["efcimg1_0_0"]["replaces"] = []  # stale state cannot bypass ownership
        with self.assertRaisesRegex(ValueError, "Separate override"):
            L.promote(r, self.catalog_path)
        _, requests = L.promotion_plan(r, L.raw_catalog(self.catalog_path))
        decision = dict(requests[0], decision="replace", reviewer="tester", reason="verified")
        with self.assertRaises(ValueError):
            L.promote(r, self.catalog_path, [dict(decision, candidate_revision="stale")])
        self.assertEqual(self.catalog_path.read_bytes(), before)
        added, disabled = L.promote(r, self.catalog_path, [decision])
        self.assertEqual(L.promote(r, self.catalog_path), ([], []))
        self.assertEqual((added, disabled), (["a"], ["old"]))
        catalog = {i.id: i for i in load_portset(self.catalog_path).items}
        self.assertTrue(catalog["a"].enabled)
        self.assertFalse(catalog["old"].enabled)
        self.assertIn("superseded by a", catalog["old"].note)
        self.assertEqual(L.rejected_targets(self.dir / "absent.json"), set())

    def test_conflicting_id_and_misdirected_verdict(self):
        r = self.result([verdict("efcimg1_1_0", "b", "confirm")])
        r["accepted"]["efcimg1_1_0"]["item"].id = "old"
        with self.assertRaisesRegex(ValueError, "ID already"):
            L.promote(r, self.catalog_path)
        with self.assertRaisesRegex(ValueError, "does not match"):
            L.promote(self.result([verdict("other", "a", "confirm")]), self.catalog_path)

    def test_menu_collision(self):
        old = PortItem(kind="character", source={}, target={"id": 8, "variant": 0},
                       options={"menu_sheet": True}, enabled=True, id="body")
        new = item("menu", "fldchr8_0_1", enabled=True)
        _, requests = L.promotion_plan({"accepted": {"fldchr8_0_1": {"item": new}}}, PortSet([old]))
        self.assertEqual(requests[0]["existing"], "body")


if __name__ == "__main__":
    unittest.main()
