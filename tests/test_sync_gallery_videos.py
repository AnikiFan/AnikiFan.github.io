import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.sync_gallery_videos import sync


class VideoSyncTests(unittest.TestCase):
    def test_public_scope_replacement_and_withdrawal(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            state = base / "state"
            gallery = base / "图库"
            album = gallery / "散步"
            album.mkdir(parents=True)
            source = album / "river.trip.MP4"
            source.write_bytes(b"first")
            private = base / "private.mp4"
            private.write_bytes(b"private")
            (album / "symlink.mp4").symlink_to(private)
            (album / ".hidden.mp4").write_bytes(b"private")
            (album / "unpaired.preview.mp4").write_bytes(b"orphan")
            preview = source.with_suffix(".preview.mp4")
            standard = source.with_suffix(".720p.mp4")

            def encode(path, stage, *, encoder):
                self.assertEqual(path, source)
                versions = [preview] if path.read_bytes() == b"small" else [standard, preview]
                results = [Path(stage) / v.name for v in versions]
                for result in results:
                    result.write_bytes(path.read_bytes())
                return results

            with patch("scripts.sync_gallery_videos.prepare", side_effect=encode) as prepare:
                self.assertTrue(sync(gallery, state, "libx264"))
                self.assertTrue(sync(gallery, state, "libx264"))
                self.assertEqual(prepare.call_count, 1)
                source.write_bytes(b"small")
                self.assertTrue(sync(gallery, state, "libx264"))
                self.assertEqual(preview.read_bytes(), b"small")
                self.assertFalse(standard.exists())
                source.unlink()
                self.assertTrue(sync(gallery, state, "libx264"))
                self.assertFalse(preview.exists())
                self.assertEqual(len(list((state / "withdrawn").iterdir())), 2)
                self.assertEqual(json.loads((state / "index.json").read_text()), {})
                self.assertEqual((album / "unpaired.preview.mp4").read_bytes(), b"orphan")

    def test_failed_or_changed_source_can_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            gallery, state = base / "gallery", base / "state"
            gallery.mkdir()
            source = gallery / "f.mp4"
            source.write_bytes(b"1")

            def encode(path, stage, *, encoder):
                path.write_bytes(b"new bytes during encoding")
                out = Path(stage) / "f.preview.mp4"
                out.write_bytes(b"old bytes")
                return [out]

            with patch("scripts.sync_gallery_videos.prepare", side_effect=encode):
                self.assertFalse(sync(gallery, state, "libx264"))
            self.assertFalse((gallery / "f.preview.mp4").exists())
            self.assertFalse((state / "index.json").exists())
