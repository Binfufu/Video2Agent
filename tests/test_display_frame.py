from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from video2agent.media import extract_display_frame
from video2agent.util import Video2AgentError, run

FFMPEG = os.environ.get("FFMPEG_BIN") or shutil.which("ffmpeg")


@unittest.skipUnless(FFMPEG, "FFmpeg with libx264 required")
class DisplayFrameTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.video = self.root / "source.mp4"
        self.output = self.root / "display.png"

    def generate(self, fps, bright, extra=""):
        run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"color=black:s=64x48:r={fps}:d=5",
             "-vf", f"drawbox=c=white:t=fill:enable='{bright}'{extra}", "-fps_mode", "vfr",
             "-c:v", "mpeg4" if os.getenv("V2A_TEST_PYAV_FIXTURES") == "1" else "libx264",
             "-g", "24", "-threads", "1", str(self.video)], check=True)

    def verify_frames(self, expected):
        for ms, white in expected.items():
            with self.subTest(ms=ms):
                out = extract_display_frame(self.video, ms, self.output, fmt="png", width=32, home=self.root)
                with Image.open(out) as image:
                    self.assertEqual(image.size, (32, 24))
                    self.assertEqual(image.convert("L").getpixel((16, 12)) > 128, white)

    def test_120fps_single_frame_both_sides_of_seek_threshold(self):
        self.generate("120", "eq(n,137)+eq(n,377)+eq(n,599)")
        self.verify_frames({0: False, 1141: False, 1142: True, 1149: True, 1150: False,
                            3141: False, 3142: True, 3149: True, 3150: False,
                            4991: False, 4992: True, 4999: True})
        previous = self.output.read_bytes()
        with self.assertRaises(Video2AgentError):
            extract_display_frame(self.video, 5000, self.output, fmt="png", home=self.root)
        self.assertEqual(self.output.read_bytes(), previous)

    def test_common_rates(self):
        for fps, index, start, end in (("25", 25, 1000, 1040), ("24000/1001", 5, 209, 251),
                                       ("30000/1001", 30, 1001, 1035), ("60", 1, 17, 34)):
            with self.subTest(fps=fps):
                self.generate(fps, f"eq(n,{index})")
                self.verify_frames({start - 1: False, start: True, end - 1: True, end: False})

    def test_vfr_holding_frame_longer_than_preroll(self):
        self.generate("10", "eq(n,5)", ",select='lte(n,5)+gte(n,40)'")
        self.verify_frames({499: False, 500: True, 2999: True, 3999: True, 4000: False})
