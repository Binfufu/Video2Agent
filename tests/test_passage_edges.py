"""Cross-video passages must preserve cue boundaries and independent evidence."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from video2agent.config import Config
from video2agent.cross_search import search_sources
from video2agent.db import Database
from video2agent.text import tokens_for_search


class PassageEdgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Config(Path(tmp.name))
        self.db = Database(self.cfg.db_path)
        self.addCleanup(self.db.close)

    def insert(self, vid, cues):
        self.db.upsert_video(dict(id=vid, status="ready", source_kind="local", source_uri=f"local:{vid}",
                                  title=vid, duration_ms=200_000))
        self.db.insert_segments(vid, [
            dict(start_ms=start, end_ms=start + 900, text=text, tokens=tokens_for_search(text),
                 speaker=speaker, source="caption")
            for start, text, speaker in cues
        ])

    def test_chinese_phrase_split_between_adjacent_cues(self):
        self.insert("a", [(0, "这里讲人工", "A"), (1000, "智能模型", "A")])
        rows = search_sources(self.cfg, ["人工智能"])["results"]
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0].get("partial_match"))
        self.assertIn("人工智能", "".join(rows[0]["snippet"].split()))
        self.assertEqual((rows[0]["timecode"], rows[0]["end_timecode"]), ("00:00:00.000", "00:00:01.900"))

    def test_repeated_cues_cannot_hide_the_second_term(self):
        words = ["copper"] * 30 + ["zinc"] * 30
        self.insert("a", [(3000 * i, word, "A") for i, word in enumerate(words)])
        rows = search_sources(self.cfg, ["copper", "zinc"], per_video=2, limit=2)["results"]
        self.assertCountEqual([r["snippet"] for r in rows], ["copper", "zinc"])

    def test_mismatched_captions_do_not_suppress_independent_ocr(self):
        self.insert("a", [(0, "copper", "A")])
        self.db.insert_ocr_tracks("a", [dict(start_ms=0, end_ms=1000, text="zinc", tokens="zinc", confidence=.99)])
        with patch("video2agent.pipeline._stored_caption_mismatch", return_value=True):
            rows = search_sources(self.cfg, ["zinc"], modalities=["ocr"])["results"]
        self.assertEqual([(r["video_id"], r["source"], r["snippet"]) for r in rows], [("a", "ocr_track", "zinc")])

    def test_speaker_change_or_long_pause_breaks_a_phrase(self):
        self.insert("speaker", [(0, "这里讲人工智", "A"), (1000, "能模型", "B")])
        self.insert("pause", [(0, "这里讲人工智", "A"), (9000, "能模型", "A")])
        for vid in ("speaker", "pause"):
            with self.subTest(vid=vid):
                rows = search_sources(self.cfg, ["人工智能"], video_ids=[vid])["results"]
                for row in rows:
                    self.assertTrue(row.get("partial_match"))
                    self.assertNotIn("人工智能", "".join(row["snippet"].split()))
