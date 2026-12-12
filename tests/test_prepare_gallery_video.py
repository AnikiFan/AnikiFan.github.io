import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.prepare_gallery_video import prepare


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class PrepareVideoTests(unittest.TestCase):
    def test_real_rotated_stream_and_optional_audio(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            base = root / "camera.mp4"
            source = root / "旅程.MP4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "color=c=green:s=1280x800:r=25", "-t", "0.8", "-c:v", "libx264",
                            "-threads", "2", "-pix_fmt", "yuv420p", str(base)], check=True)
            subprocess.run(["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", str(base),
                            "-c", "copy", str(source)], check=True)
            output = root / "ready"
            files = prepare(source, output)
            self.assertEqual([p.name for p in files], ["旅程.720p.mp4", "旅程.480p.mp4", "旅程.preview.mp4"])
            for p, size in zip(files, [(720, 1152), (480, 768), (300, 480)], strict=True):
                data = subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                                                "-of", "json", str(p)])
                streams = json.loads(data)["streams"]
                self.assertEqual([s["codec_name"] for s in streams], ["h264"])
                self.assertEqual((streams[0]["width"], streams[0]["height"]), size)
                self.assertFalse(any(sd.get("rotation") for sd in streams[0].get("side_data_list", [])))
            with self.assertRaises(FileExistsError):
                prepare(source, output)
            self.assertEqual(set(output.iterdir()), set(files))

    def test_small_source_has_only_muted_preview(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "small.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "color=s=320x180:r=25", "-f", "lavfi", "-i", "sine=frequency=330",
                            "-t", "0.4", "-c:v", "libx264", "-threads", "2",
                            "-pix_fmt", "yuv420p", "-c:a", "aac", str(source)], check=True)
            files = prepare(source, root, preview_start=34)
            self.assertEqual(files, [root / "small.preview.mp4"])
            data = subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                                            "-of", "json", str(files[0])])
            streams = json.loads(data)["streams"]
            self.assertEqual(len(streams), 1)
            self.assertEqual((streams[0]["width"], streams[0]["height"]), (320, 180))
            self.assertLess(abs(float(streams[0]["duration"]) - 0.4), 1 / 16)
