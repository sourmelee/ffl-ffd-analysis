"""Regression coverage for preserving raw tracks while exporting MIDI in batches."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ffd.music.midi import MldTrack, export_mld_batch


class MldMidiExportTests(TestCase):
    def test_preserves_colliding_tracks_and_reports_only_the_failed_conversion(self):
        tracks = [
            MldTrack("Mobile", "Theme.mld", b"first"),
            MldTrack("Mobile", "theme.MLD", b"second"),
            MldTrack("Android", "Theme.mld", b"third"),
        ]

        def convert(java, jar, paths, folder):
            self.assertEqual([path.read_bytes() for path in paths], [b"first", b"second", b"third"])
            paths[0].with_suffix(".mid").write_bytes(b"MThd")
            paths[2].with_suffix(".mid").write_bytes(b"MThd")
            return {1: "Invalid MFi track"}, ""

        with TemporaryDirectory() as directory, patch("ffd.music.midi._convert", side_effect=convert):
            destination = Path(directory)
            (destination / "mld-midi").mkdir()
            previous = destination / "mld-midi" / "Theme.mld"
            previous.write_bytes(b"existing")

            result = export_mld_batch(tracks, destination, "java", Path("mld-player.jar"))

            self.assertEqual(previous.read_bytes(), b"existing")
            self.assertEqual(result.folder.name, "mld-midi-2")
            self.assertEqual((result.extracted, result.converted, result.failed), (3, 2, 1))
            self.assertEqual((result.folder / "Mobile" / "theme_2.mld").read_bytes(), b"second")
            self.assertIn("theme_2.mld: Invalid MFi track", result.report.read_text(encoding="utf-8"))

    def test_missing_java_preserves_mld_and_reports_batch_error(self):
        tracks = [MldTrack("Mobile", "effect.mld", b"raw effect")]
        with TemporaryDirectory() as directory, patch("ffd.music.midi._convert",
                                                      side_effect=FileNotFoundError("java missing")):
            result = export_mld_batch(tracks, Path(directory), "java", Path("mld-player.jar"))
            self.assertEqual((result.extracted, result.converted, result.failed), (1, 0, 1))
            raw = result.folder / "Mobile" / "effect.mld"
            self.assertEqual(raw.read_bytes(), b"raw effect")
            self.assertFalse(raw.with_suffix(".mid").exists())
            self.assertIn("java missing", result.report.read_text(encoding="utf-8"))
