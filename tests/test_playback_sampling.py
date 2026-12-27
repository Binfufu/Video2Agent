"""Keep local recordings aligned with playback and encoded sheets pixel-identical."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image, ImageChops

from video2agent import media, pipeline
from video2agent.config import load_config
from video2agent.db import Database
from video2agent.util import run


class PlaybackSamplingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cfg = load_config(self.root / "home")
        self.video = self.root / "screen.mp4"
        self.video.write_bytes(b"test")
        self.vid = "vid_recording"
        with Database(self.cfg.db_path) as db:
            db.upsert_video({
                "id": self.vid, "source_kind": "local", "source_uri": str(self.video.resolve()),
                "source_path": str(self.video.resolve()), "status": "source_ready", "fps": 2.3,
                "title": "recording", "duration_ms": 5000, "analysis_version": "0.2",
            })

    def timeline(self):
        # Decode order differs from presentation order. A discarded edit-list
        # packet must not participate in selection. The origin is not zero.
        return {
            "format": {"start_time": "0.021"},
            "streams": [{"index": 1, "time_base": "1/90000", "start_pts": 1890,
                         "codec_name": "h264", "duration_ts": 450000}],
            "packets": [{"pts": 0, "flags": "_D_"}] + [
                {"pts": 1890 + t, "flags": "___"} for t in (0, 180001, 45000, 306000)
            ],
        }

    def decode(self, times, **kwargs):
        options = dict(fps=2.3, duration_ms=5000, width=320, fmt="jpg", prefix="unit", home=self.root)
        options.update(kwargs)
        return media.extract_held_frames(self.video, times, self.root, **options)

    def test_held_frame_does_not_jump_to_future_change(self):
        calls = []

        def fake(cmd, **kwargs):
            calls.append(cmd)
            if "-show_entries" in cmd:
                return SimpleNamespace(ok=True, stdout=json.dumps(self.timeline()))
            for tick in (45000, 180001, 306000):
                Path(cmd[-1] % tick).write_bytes(str(tick).encode())
            return SimpleNamespace(ok=True)

        with patch.object(media, "run", side_effect=fake), patch.object(media, "_ffprobe", return_value="probe"), \
                patch.object(media, "_ffmpeg", return_value="encoder"):
            frames = self.decode([500, 1999, 2000, 2001, 3400])
        self.assertEqual([x.read_text() for x in frames.values()],
                         ["45000", "45000", "45000", "180001", "306000"])
        self.assertEqual(len(set(frames.values())), 5, "in-place crops need private paths")
        self.assertIn("0:1", calls[-1])
        self.assertIn("-nostdin", calls[-1])
        self.assertEqual(calls[-1][calls[-1].index("-frames:v") + 1], "3")

    def test_incomplete_decode_does_not_relabel_files(self):
        def fake(cmd, **kwargs):
            if "-show_entries" in cmd:
                return SimpleNamespace(ok=True, stdout=json.dumps(self.timeline()))
            Path(cmd[-1] % 180001).write_bytes(b"only the second frame")
            return SimpleNamespace(ok=True)

        with patch.object(media, "run", side_effect=fake), patch.object(media, "_ffprobe", return_value="probe"), \
                patch.object(media, "_ffmpeg", return_value="encoder"):
            self.assertEqual(self.decode([500, 2200]), {})
        self.assertFalse(list(self.root.rglob("*.jpg")))

    def test_collision_retires_only_files_created_by_this_request(self):
        def fake(cmd, **kwargs):
            if "-show_entries" in cmd:
                return SimpleNamespace(ok=True, stdout=json.dumps(self.timeline()))
            for tick in (45000, 180001):
                Path(cmd[-1] % tick).write_bytes(b"fresh")
            return SimpleNamespace(ok=True)

        prior = self.root / "unit_display_2200.jpg"
        prior.write_bytes(b"previous evidence")
        with patch.object(media, "run", side_effect=fake), patch.object(media, "_ffprobe", return_value="probe"), \
                patch.object(media, "_ffmpeg", return_value="encoder"):
            self.assertEqual(self.decode([500, 2200]), {})
        self.assertEqual(prior.read_bytes(), b"previous evidence")
        self.assertEqual(list(self.root.rglob("*.jpg")), [prior])

    def test_repeated_single_frame_reuses_identical_evidence(self):
        def held(source, times, out_dir, **kwargs):
            target = out_dir / f"{kwargs['prefix']}_display_{times[0]}.jpg"
            target.write_bytes(f"width {kwargs['width']}".encode())
            return {times[0]: target}

        with patch.object(pipeline, "extract_held_frames", side_effect=held):
            paths = [Path(pipeline.frames(self.cfg, self.vid, at_ms=500, width=w)["images"][0]["path"])
                     for w in (320, 320, 640)]
        self.assertEqual(paths[0], paths[1])
        self.assertNotEqual(paths[0], paths[2])
        self.assertEqual(paths[0].read_bytes(), b"width 320")
        self.assertEqual(set(paths[0].parent.glob("*.jpg")), set(paths))

    def test_reject_ambiguous_packets_and_truncated_metadata(self):
        for change in ("origin", "duplicate", "missing", "cutoff", "unsupported", "continuous", "timebase"):
            with self.subTest(change=change):
                info = self.timeline()
                if change == "origin":
                    info["format"]["start_time"] = "0"
                elif change == "duplicate":
                    info["packets"].append(info["packets"][-1])
                elif change == "missing":
                    del info["packets"][-1]["pts"]
                elif change == "unsupported":
                    info["streams"][0]["codec_name"] = "vp9"
                elif change == "timebase":
                    info["streams"][0]["time_base"] = None
                elif change == "continuous":
                    info["packets"] = [{"pts": 1890 + t, "flags": "___"} for t in range(0, 450000, 3000)]
                else:
                    info["packets"] = [{"pts": 1890 + t, "flags": "___"} for t in range(4096)]
                result = SimpleNamespace(ok=True, stdout=json.dumps(info))
                with patch.object(media, "run", return_value=result), patch.object(media, "_ffprobe", return_value="probe"), \
                        patch.object(media, "_ffmpeg", side_effect=AssertionError("unexpected decode")):
                    self.assertEqual(self.decode([500, 2001]), {})

    def test_regular_and_long_sources_skip_extra_probe(self):
        with patch.object(media, "run", side_effect=AssertionError("unexpected probe")):
            for rate in (None, 24, 25, 30, 30000 / 1001, 60, 120):
                self.assertEqual(self.decode([100, 200], fps=rate), {})
            self.assertEqual(self.decode([100, 200], duration_ms=40001), {})
            self.assertEqual(self.decode([100, 200], fmt="png"), {})

    def test_montage_keeps_content_and_label_order(self):
        source = self.root / "source.png"
        pic = Image.new("RGB", (640, 280), (65, 96, 130))
        pic.paste("red", (0, 0, 640, 12))
        pic.paste("yellow", (0, 268, 640, 280))
        pic.save(source)
        tiles = [{"path": str(source), "label": f"00:00:{i:02}.000", "t_ms": i * 1000} for i in range(4)]
        original, regular = pipeline._montage(self.cfg, self.vid, tiles, filename="original.jpg")
        for prefix in ("coverage_sheet", "window_sheet", "moments_sheet"):
            with self.subTest(prefix=prefix):
                encoded, meta = pipeline._montage(self.cfg, self.vid, tiles, filename=prefix + "_unit.jpg")
                self.assertEqual(regular, meta)
                self.assertLess(Path(encoded).stat().st_size, Path(original).stat().st_size)
                with Image.open(original) as a, Image.open(encoded) as b:
                    self.assertEqual(a.size, b.size)
                    self.assertIsNone(ImageChops.difference(a, b).getbbox())

    def test_sheet_preserves_portrait_labels_and_mixed_aspects(self):
        def tile(name, size):
            src = self.root / name
            Image.new("RGB", size, "white").save(src)
            return {"path": str(src), "label": "12:59:59.999", "t_ms": 46799999}

        def rendered(tiles, prefix, detail=False):
            path, meta = pipeline._montage(self.cfg, self.vid, tiles, filename=prefix + "_test.jpg", detail=detail)
            self.assertEqual([m["timecode"] for m in meta], ["12:59:59.999"] * len(tiles))
            with Image.open(path) as im:
                return im.size

        portrait = tile("phone.png", (120, 480))
        landscape = tile("other.png", (480, 120))
        w, h = rendered([portrait], "original")
        cw, ch = rendered([portrait], "moments_sheet")
        self.assertEqual(cw, w)
        self.assertGreaterEqual(cw, 160)
        self.assertEqual(h, ch)
        for tiles, detail in (([portrait, landscape], False), ([portrait], True)):
            self.assertEqual(rendered(tiles, "original", detail), rendered(tiles, "window_sheet", detail))

    @unittest.skipUnless((os.environ.get("FFMPEG_BIN") or shutil.which("ffmpeg"))
                         and (os.environ.get("FFPROBE_BIN") or shutil.which("ffprobe"))
                         and os.getenv("V2A_TEST_PYAV_FIXTURES") != "1", "requires FFmpeg with libx264")
    def test_visible_state_survives_a_long_hold_and_independent_crops(self):
        run([os.environ.get("FFMPEG_BIN") or "ffmpeg", "-nostdin", "-v", "error", "-y",
             "-f", "lavfi", "-i", "color=black:s=120x80:r=10:d=5", "-vf",
             "drawbox=c=white:t=fill:enable='eq(n,5)',select='lte(n,5)+gte(n,40)'",
             "-fps_mode", "vfr", "-c:v", "libx264", "-threads", "1", str(self.video)], check=True)
        result = pipeline.frames(self.cfg, self.vid, at_list_ms=[500, 2901, 3999, 4000],
                                 crop=(.25, .25, .5, .5), sheet=False)
        self.assertEqual([f["t_ms"] for f in result["images"]], [500, 2901, 3999, 4000])
        for i, frame in enumerate(result["images"]):
            with Image.open(frame["path"]) as im:
                self.assertEqual(im.size, (60, 40))
                self.assertEqual(im.convert("L").getpixel((30, 20)) > 128, i < 3)
        held = pipeline.frames(self.cfg, self.vid, at_ms=2901, sheet=False)
        with Image.open(held["images"][0]["path"]) as im:
            self.assertGreater(im.convert("L").getpixel((60, 40)), 200)
