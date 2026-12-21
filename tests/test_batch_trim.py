"""Batch decoder filter order and seeking. No FFmpeg installation required."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from video2agent import media


def _values(command, flag):
    return [command[i + 1] for i, item in enumerate(command) if item == flag]


class DecodePlanningTests(unittest.TestCase):
    def _plan(self, times, *, width=640):
        with tempfile.TemporaryDirectory() as tmp:
            def render(command, **_options):
                for arg in command:
                    if arg.endswith(".jpg"):
                        Path(arg).write_bytes(b"frame")
                return SimpleNamespace(ok=True)

            with patch.object(media, "_ffmpeg", return_value="ffmpeg"), \
                    patch.object(media, "run", side_effect=render) as run:
                result = media.extract_frames_batch("input.mp4", times, tmp, width=width)
            self.assertEqual(sorted(result), sorted(set(times)))
            self.assertEqual(run.call_count, 1)
            return run.call_args.args[0]

    def test_shared_decoder_keeps_relative_seeks_with_preroll_trim_before_scale(self):
        cmd = self._plan([0, 350, 500, 7_000, 7_125])
        self.assertEqual(_values(cmd, "-ss"),
                         ["0.000", "5.000", "0.000", "0.350", "0.500", "2.000", "2.125"])
        filters = _values(cmd, "-vf")
        self.assertTrue(all(f.startswith("scale=") for f in filters[:2]))
        for f, start in zip(filters[2:], ["0.250", "1.750", "1.875"]):
            self.assertTrue(f.startswith(f"trim=start={start},scale="))
            self.assertNotIn("setpts", f)
        self.assertEqual(_values(cmd, "-threads"), ["1", "1"])
        self.assertEqual(_values(cmd, "-threads:v"), ["1"] * 5)

    def test_native_size_does_not_introduce_a_video_filter(self):
        self.assertNotIn("-vf", self._plan([7000, 8000], width=0))
