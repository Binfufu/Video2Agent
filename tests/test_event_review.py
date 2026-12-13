import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from video2agent.config import Config
from video2agent.db import Database
from video2agent.event_review import _audio, inspect_at, peaks, review, seed_point
from video2agent.perception import perceive
from video2agent.util import Video2AgentError

FFMPEG = shutil.which("ffmpeg")


class EventReviewTests(unittest.TestCase):
    def test_sheet_uses_real_neighbours_and_fits_one_request(self):
        times = [1000, 1008.331, 1030, 1052, 1120.5, 1191]
        self.assertEqual(inspect_at(times, [1120.5, 1030, 1030]),
                         "1000ms,1008ms,1030ms,1052ms,1120ms,1191ms")
        self.assertEqual(inspect_at(times, []), "")
        self.assertEqual(len(inspect_at(list(range(50)), [3, 6, 9, 12, 15, 18]).split(",")), 16)

    def test_spaced_candidates_on_file_timeline(self):
        self.assertEqual(peaks([8500, 8600, 8700, 9100], [4., 12., 7.]), [8700, 9100])
        self.assertEqual(peaks([0, 500], [0.01]), [])

    def test_seed_and_incompatible_modes(self):
        self.assertEqual(seed_point("0.5,0.5"), (80, 44))
        for track in ("0,0", "nan,1", "0.1", "1.2,0.5", "  ", "0.5,0.02"):
            with self.subTest(track=track), self.assertRaises(Video2AgentError):
                perceive(None, "vid_test", track=track)
        with self.assertRaises(Video2AgentError):
            perceive(None, "vid_test", events=True, compare_video_id="vid_other")

    def test_expensive_or_invalid_window_does_not_fetch_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(home=Path(tmp))
            with Database(cfg.db_path) as db:
                db.upsert_video(dict(id="vid_test", source_kind="url", source_uri="https://example.invalid/demo",
                                     duration_ms=9000, status="ready", meta_json='{"media_state":"deferred"}'))
            with patch("video2agent.pipeline.ensure_media_ready") as fetch:
                for opts in ({}, {"start_ms": 0, "end_ms": 8001}, {"start_ms": 300, "end_ms": 300},
                             {"start_ms": -1, "end_ms": 200}, {"start_ms": 9300, "end_ms": 9400}):
                    with self.subTest(opts=opts), self.assertRaises(Video2AgentError):
                        perceive(cfg, "vid_test", events=True, **opts)
                fetch.assert_not_called()

    def test_audio_does_not_collapse_a_gap_or_shift_a_delayed_onset(self):
        raw = np.zeros(160, dtype="<f4").tobytes()
        row = b"[Parsed_ashowinfo_2 @ 00] n:0 pts:1600 pts_time:0.1 nb_samples:160\n"
        with patch("video2agent.event_review._decode", return_value=subprocess.CompletedProcess([], 0, raw, row)):
            audio, offset, status = _audio([], 2000, 3000)
            self.assertEqual((audio.size, offset, status), (160, 2100, "measured"))
        rows = row + row.replace(b"1600", b"3200")
        with patch("video2agent.event_review._decode", return_value=subprocess.CompletedProcess([], 0, raw * 2, rows)):
            self.assertEqual(_audio([], 2000, 3000), (None, None, "discontinuous"))

    def test_missing_timestamps_cannot_fabricate_frame_times(self):
        with patch("video2agent.event_review._decode",
                   return_value=subprocess.CompletedProcess([], 0, bytes(160 * 90), b"")):
            with self.assertRaises(Video2AgentError) as cm:
                review("decoder", "private-path", 0, 500)
        self.assertNotIn("private-path", str(cm.exception))
        self.assertEqual(cm.exception.code, "E_DECODE")


@unittest.skipUnless(FFMPEG and shutil.which("ffprobe"), "media runtime required")
class EventDecodeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cfg = Config(home=self.root / "library")
        self.src = self.root / "fixture.mkv"

    def register(self, args):
        subprocess.run([FFMPEG, "-nostdin", "-loglevel", "error", *args, "-c:v", "rawvideo", "-pix_fmt", "yuv420p",
                        "-threads", "1", "-f", "nut", str(self.src)], capture_output=True, timeout=15, check=True)
        with Database(self.cfg.db_path) as db:
            row = db.upsert_video(dict(source_kind="local", source_path=str(self.src), status="ready",
                                       source_uri=str(self.src), duration_ms=2000, source_size=self.src.stat().st_size))
        return row["id"]

    def test_single_frame_flash_and_sound_with_absolute_times(self):
        vid = self.register(["-f", "lavfi", "-i", "color=black:s=160x90:r=120:d=2",
                             "-f", "lavfi", "-i", "sine=frequency=800:sample_rate=16000:duration=2",
                             "-af", "volume=0:enable='lt(t,1)'", "-c:a", "pcm_s16le",
                             "-vf", "drawbox=c=white:t=fill:enable='eq(n,137)'"])
        data = perceive(self.cfg, vid, events=True, start_ms=900, end_ms=1400)
        self.assertNotIn(str(self.root), json.dumps(data))
        ev = data["events"]
        self.assertAlmostEqual(ev["peaks_ms"][0], 1141.667, delta=0.1)
        self.assertIn("1141ms", ev["inspect_at"].split(","))
        self.assertEqual([e["kind"] for e in ev["edges"]], ["global", "global"])
        self.assertEqual(ev["coverage"]["audio_status"], "measured")
        self.assertTrue(any(1000 <= s["ms"] < 1080 for s in ev["sounds"]), ev["sounds"])
        self.assertTrue(ev["coverage"]["frames"] >= 59)
        self.assertFalse(ev["coverage"]["frame_cap"])
        capped = perceive(self.cfg, vid, events=True, start_ms=900, end_ms=1400, max_frames=10)["events"]
        self.assertEqual(capped["coverage"]["frames"], 10)
        self.assertTrue(capped["coverage"]["frame_cap"])
        self.assertEqual(capped["peaks_ms"], [])

    def test_tracking_and_auto_review_with_no_audio(self):
        vid = self.register(["-f", "lavfi", "-i", "color=black:s=160x90:r=25:d=2",
                             "-f", "lavfi", "-i", "color=white:s=6x6:r=25:d=2",
                             "-filter_complex", "[0:v][1:v]overlay=x='40+50*t':y=42:shortest=1"])
        data = perceive(self.cfg, vid, track="0.27,0.5", roi="0,0,1,1", brief=True)
        ev = data["events"]
        self.assertEqual(ev["coverage"]["audio_status"], "absent")
        self.assertFalse(ev["sounds"])
        self.assertIsNone(ev["track"]["stop"])
        self.assertGreater(ev["track"]["path"][-1][1], 135)
        auto = perceive(self.cfg, vid, start_ms=0, end_ms=1000)
        self.assertIn("events", auto)
        self.assertIn("shots", auto)
        with patch("video2agent.perception.review") as precise:
            perceive(self.cfg, vid, start_ms=0, end_ms=1000, brief=True)
            perceive(self.cfg, vid)
            precise.assert_not_called()
        with self.src.open("ab") as out:
            out.write(b"changed")
        with self.assertRaises(Video2AgentError) as cm:
            perceive(self.cfg, vid, events=True)
        self.assertEqual(cm.exception.code, "E_SOURCE_CHANGED")
