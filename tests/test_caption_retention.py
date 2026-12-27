"""An unusable replacement sidecar should leave a valid local transcript intact."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from video2agent import cli, pipeline
from video2agent.config import load_config
from video2agent.db import Database
from video2agent.util import Video2AgentError, format_timecode


class LocalCaptionRetentionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cfg = load_config(Path(folder.name))
        self.file = self.cfg.home / "clip.mp4"
        self.file.touch()
        self.source = dict(kind="local", uri=str(self.file), path=str(self.file), platform="local",
                           title="clip", sha256="b"*64, meta={}, id="vid_hold",
                           probe=dict(duration_ms=100000, has_video=True, has_audio=False))
        self.enterContext(patch.object(pipeline.cloud, "asr_ready", return_value=False))
        self.enterContext(patch.object(pipeline, "_local_asr_route", return_value=(False, None)))
        self.enterContext(patch.object(pipeline, "_hardsub_eligible", return_value=False))

    def analyze(self, lines, force=False):
        cues = "\n\n".join(f"{format_timecode(a)} --> {format_timecode(b)}\n{text}" for a, b, text in lines)
        self.file.with_suffix(".vtt").write_text("WEBVTT\n\n"+cues+"\n", encoding="utf8")
        return pipeline._analyze(self.cfg, str(self.file), resolved_source=dict(self.source),
                                 media="auto", force=force, need_index=False)

    def stored(self, vid):
        with Database(self.cfg.db_path) as db:
            self.assertEqual(db.get_video(vid)["status"], "ready")
            return [(r["start_ms"], r["end_ms"], r["text"]) for r in db.get_segments(vid)]

    def test_short_overrun_clips_or_drops_unplayable_cues(self):
        out = self.analyze([(0, 62000, "Opening"), (75000, 101000, "Closing"), (101000, 103000, "Past")])
        self.assertEqual(self.stored(out["video_id"]), [(0, 62000, "Opening"), (75000, 100000, "Closing")])
        self.assertIn("TRANSCRIPT_OUT_OF_RANGE", str(out))
        self.assertEqual(pipeline.search(self.cfg, "Past", video_id=out["video_id"])["results"], [])

    def test_forced_replacement_with_nothing_left_after_clipping_is_safe(self):
        good = [(0, 50000, "Opening"), (50000, 100000, "Closing")]
        vid = self.analyze(good)["video_id"]
        with self.assertRaises(Video2AgentError) as error:
            self.analyze([(100000, 101000, "Past")], force=True)
        self.assertEqual(error.exception.code, "E_CAPTION_CONTENT_MISMATCH")
        self.assertEqual(self.stored(vid), good)
        self.assertIn("Closing", str(cli.read_transcript(self.cfg, vid)))
        edited = [(0, 50000, "Correction"), good[1]]
        self.analyze(edited, force=True)
        self.assertEqual(self.stored(vid), edited)

    def test_unrelated_long_replacement_does_not_overwrite_complete_captions(self):
        good = [(i*1000, (i+1)*1000, f"canvas{i}") for i in range(100)]
        vid = self.analyze(good)["video_id"]
        with self.assertRaises(Video2AgentError):
            self.analyze([(i*1000, (i+1)*1000, f"ocean{i+101}") for i in range(65)], force=True)
        self.assertEqual(self.stored(vid), good)
