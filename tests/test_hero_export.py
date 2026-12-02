"""Offline tests for CHiP's read-only hero export packaging logic."""

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from chip_hero_export import package_parts, safe_filename, season_hint


class HeroExportTests(unittest.TestCase):
    def test_season_detection_is_conservative(self):
        self.assertEqual(season_hint("RANDOR — SSR S1 Mobile"), "S1")
        self.assertEqual(season_hint("Season 8 - Hero Guide"), "S8")
        self.assertEqual(season_hint("S10 Vypher Guide"), "S10")
        self.assertIsNone(season_hint("SSR Mystery Hero"))

    def test_safe_attachment_name(self):
        self.assertEqual(safe_filename("../../hero image!.png"), "hero_image_.png")
        self.assertEqual(safe_filename(".."), "attachment")

    def test_zip_parts_are_independently_extractable(self):
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch)
            payload = folder / "payload"
            payload.mkdir()
            (payload / "index.md").write_text("Index", encoding="utf-8")
            (payload / "records.json").write_text("[]", encoding="utf-8")
            (payload / "manifest.json").write_text(
                json.dumps({"warnings": []}), encoding="utf-8"
            )
            images = payload / "heroes" / "S1" / "123" / "attachments"
            images.mkdir(parents=True)
            # Incompressible payloads force a second archive part.
            (images / "img1.png").write_bytes(__import__("os").urandom(4 * 1024 * 1024))
            (images / "img2.png").write_bytes(__import__("os").urandom(4 * 1024 * 1024))
            warnings = []
            names = package_parts(payload, folder, "20261201T000000Z_12345678", warnings)
            self.assertGreaterEqual(len(names), 2)
            contained = set()
            for name in names:
                archive_path = folder / name
                self.assertLessEqual(archive_path.stat().st_size, 7 * 1024 * 1024)
                with zipfile.ZipFile(archive_path) as archive:
                    self.assertIsNone(archive.testzip())
                    contained.update(archive.namelist())
                    self.assertIn("README_FIRST.txt", archive.namelist())
            self.assertIn("manifest.json", contained)
            self.assertIn("records.json", contained)
            self.assertIn("heroes/S1/123/attachments/img1.png", contained)
            self.assertIn("heroes/S1/123/attachments/img2.png", contained)
            self.assertEqual(warnings, [])

    def test_oversized_media_is_reported(self):
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch)
            payload = folder / "payload"
            payload.mkdir()
            (payload / "manifest.json").write_text(
                json.dumps({"warnings": []}), encoding="utf-8"
            )
            (payload / "too_big.png").write_bytes(b"x" * (7 * 1024 * 1024))
            warnings = []
            names = package_parts(payload, folder, "20261201T000000Z_12345678", warnings)
            self.assertEqual(len(names), 1)
            self.assertTrue(any("too_big.png" in warning for warning in warnings))
            with zipfile.ZipFile(folder / names[0]) as archive:
                self.assertIn("manifest.json", archive.namelist())
                manifest = json.loads(archive.read("manifest.json"))
                self.assertTrue(manifest["warnings"])
                self.assertNotIn("too_big.png", archive.namelist())


if __name__ == "__main__":
    unittest.main()
