"""Correlation atlas: ground truth, calibration, tier rules and the resumable runner (synthetic data)."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ffd.correlation import calibrate, characters, ground_truth, monsters, pictures, runner, tilesets


def portset(*items):
    return {"format": "fforacle-ports", "version": 1, "items": list(items)}


def monster_item(rid, mid, var, entry, pal, enabled=True):
    return {"id": rid, "enabled": enabled, "kind": "monster", "source": {"slot": "Chapter1", "pack": "ene.dat", "entry": entry, "palette": pal},
            "target": {"id": mid, "variant": var, "mode": "replace"}, "options": {"scale": 2}}


class GroundTruthTests(unittest.TestCase):
    def test_status_ladder_and_verdicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            (root / "data/approved_ports.json").write_text(json.dumps(portset(monster_item("a", 1, 0, 1, 0))))
            (root / "data/asset_review_candidates.json").write_text(json.dumps(portset(monster_item("d", 2, 0, 2, 0, False))))
            props = root / "local/asset_review/claude_proposals"
            props.mkdir(parents=True)
            (props / "p.json").write_text(json.dumps(portset(monster_item("claude-mon3_0", 3, 0, 3, 0, False),
                                                             monster_item("claude-mon4_0", 4, 0, 9, 0, False))))
            fb = root / "local/asset_review/feedback"
            fb.mkdir(parents=True)
            (fb / "f.json").write_text(json.dumps({"format": "fforacle-asset-review", "version": 2, "assets": [
                {"asset": "mon3_0", "candidate": "claude-mon3_0", "decision": "confirm", "directions": []},
                {"asset": "mon4_0", "candidate": "claude-mon4_0", "decision": "revise", "directions": []}]}))
            records = ground_truth.collect(root)
            status = {r["target"]: r["status"] for r in records}
            self.assertEqual(status, {"mon1_0": "approved", "mon2_0": "draft", "mon3_0": "reviewed", "mon4_0": "proposal"})
            best = ground_truth.best_by_target(records)
            self.assertNotIn("mon4_0", best)           # a revise verdict removes a non-approved record
            self.assertEqual(best["mon3_0"]["status"], "reviewed")

    def test_character_menu_companions_count_as_covered(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            item = {"id": "c", "enabled": True, "kind": "character", "source": {"slot": "Chapter1", "pack": "chpk.dat", "entry": 30, "palette": 2},
                    "target": {"id": 30, "variant": 2, "mode": "replace"}, "options": {}}
            off = dict(item, id="d", target={"id": 31, "variant": 0, "mode": "replace"}, options={"menu_sheet": False})
            (root / "data/approved_ports.json").write_text(json.dumps(portset(item, off)))
            targets = {r["target"] for r in ground_truth.collect(root)}
            self.assertEqual(targets, {"fldchr30_2", "fldchr30_2_1", "fldchr31_0"})


class CalibrationAndTierTests(unittest.TestCase):
    def test_calibrate_counts_top_pick_and_entry(self):
        truth = {"mon1_0": {"kind": "monster", "status": "approved", "source": {"pack": "ene.dat", "entry": 1, "palette": 0}},
                 "mon2_3": {"kind": "monster", "status": "approved", "source": {"pack": "ene.dat", "entry": 2, "palette": 0}}}
        cand = lambda e, p, ev: {"pack": "ene.dat", "entry": e, "palette": p, "fit": 0.9, "colour": 10, "evidence": ev}
        results = {"mon1_0": {"candidates": [cand(1, 0, ["same id", "same palette"])]},
                   "mon2_3": {"candidates": [cand(2, 1, ["same id"])]}}
        table = calibrate.calibrate(results, truth, monsters.tier, family="monster")
        self.assertEqual(table["high"]["precision"], 1.0)
        self.assertEqual((table["remap"]["precision"], table["remap"]["entry_precision"]), (0.0, 1.0))

    def test_monster_rank_prefers_evidence(self):
        row = {"candidates": [{"entry": 9, "palette": 0, "fit": 0.95, "colour": 5, "evidence": []},
                              {"entry": 4, "palette": 2, "fit": 0.8, "colour": 30, "evidence": ["same id", "same palette"]}]}
        self.assertEqual(monsters.tier(row)[1]["entry"], 4)
        self.assertEqual(monsters.tier({"candidates": []})[0], "none")

    def test_tileset_same_id_wins(self):
        row = {"candidates": [{"entry": 7, "palette": 0, "coverage": 0.8, "exact": 0, "native_layout": 0, "evidence": []},
                              {"entry": 3, "palette": 1, "coverage": 0.05, "exact": 0, "native_layout": 0, "evidence": ["same id", "same palette"]}]}
        self.assertEqual(tilesets.tier(row)[0], "same id")
        row["candidates"] = row["candidates"][:1]
        self.assertEqual(tilesets.tier(row)[0], "covered")

    def test_picture_and_character_tiers(self):
        pic = {"pack": "bip.dat#2", "entry": 5, "palette": 0, "iou": 1.0, "colour": 0.5, "evidence": ["exact", "same index"]}
        self.assertEqual(pictures.tier({"candidates": [pic], "cover_exact": 0.97})[0], "exact")
        self.assertEqual(pictures.tier({"candidates": [dict(pic, evidence=["same index"], iou=0.85)], "cover_exact": 0})[0], "redrawn")
        party = {"entry": 30, "palette": 1, "pose_score": 0.5, "evidence": ["party job/member"]}
        alike = {"entry": 77, "palette": 0, "pose_score": 0.9, "evidence": []}
        ranked = characters.rank([alike, party])
        self.assertEqual(ranked[0]["entry"], 30)
        self.assertEqual(characters.tier({"candidates": ranked})[0], "high")
        self.assertEqual(characters.tier({"candidates": [alike]})[0], "look-alike")


class RunnerTests(unittest.TestCase):
    def test_budget_and_resume(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(runner, "CACHE", Path(tmp)):
            clock = iter(range(100))
            with mock.patch.object(runner.time, "monotonic", lambda: next(clock)):
                done, remaining = runner.run("x", ["a", "b", "c"], lambda t: {"v": t}, budget=1.5, log=lambda *_: None)
            self.assertEqual((len(done), remaining), (1, 2))   # stops once the budget is spent
            done, remaining = runner.run("x", ["a", "b", "c"], lambda t: {"v": t}, budget=100, log=lambda *_: None)
            self.assertEqual((sorted(done), remaining), (["a", "b", "c"], 0))
            self.assertEqual(runner.cached("x")["c"]["v"], "c")


if __name__ == "__main__":
    unittest.main()
