"""Cross-script captions require independent timing, not a translated-title guess."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from video2agent import cli, pipeline
from video2agent.captions import caption_content_mismatch, different_caption_scripts
from video2agent.config import load_config
from video2agent.cross_search import search_sources
from video2agent.db import Database
from video2agent.text import tokens_for_search
from video2agent.util import Video2AgentError

TITLE = "Documenting a changing coastline"


def timed(n=20, *, en=False):
    rows = []
    for i in range(n):
        text = f"The team recorded the coastline from the upper deck at station {i}." if en else f"第{i}次在观景台测量海岸线的变化。"
        rows.append(dict(start_ms=i*3000, end_ms=(i+1)*3000, source="caption",
                         text=text, tokens=tokens_for_search(text)))
    return rows


class TranslationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cfg = load_config(Path(temp.name))
        self.db = Database(self.cfg.db_path)
        self.addCleanup(self.db.close)

    def store(self, vid, cues, *, title=TITLE, duration=60000, platform="web", track=None):
        metrics = dict(transcript_source="caption", caption_track=track)
        self.db.upsert_video(dict(id=vid, status="ready", title=title, platform=platform,
                                  duration_ms=duration, source_kind="url", source_uri="https://example.org/"+vid,
                                  meta_json=json.dumps(dict(analysis_metrics=metrics))))
        self.db.insert_segments(vid, cues)
        return self.db.get_video(vid)

    def test_aligned_translation_can_be_read_and_searched_without_rewriting_the_track(self):
        segs = timed()
        self.assertTrue(caption_content_mismatch(segs, TITLE))
        video = self.store("a", segs)
        self.assertFalse(pipeline._stored_caption_mismatch(self.db, video))
        for compact in (True, False):
            out = cli.read_transcript(self.cfg, "a", compact=compact)
            self.assertEqual([w["code"] for w in out["warnings"]], ["POSSIBLE_TRANSLATION"])
        for scope in ({"video_id": "a"}, {}):
            result = pipeline.search(self.cfg, "海岸线", **scope)
            self.assertTrue(result["results"])
            self.assertIn("POSSIBLE_TRANSLATION", [w["code"] for w in result["warnings"]])
        out = search_sources(self.cfg, ["海岸线"])
        self.assertTrue(all(r["possible_translation"] for r in out["results"]))
        self.assertEqual([w["code"] for w in out["warnings"]].count("POSSIBLE_TRANSLATION"), 1)
        self.assertEqual(self.db.get_video("a"), video)

    def test_long_track_uses_true_tail_and_does_not_require_fetching_all_lines(self):
        for vid, duration, bad in (("ok", 910000, False), ("late", 800000, True), ("early", 1210000, True)):
            v = self.store(vid, timed(300), duration=duration)
            with patch.object(self.db, "get_segments", wraps=self.db.get_segments) as get:
                self.assertEqual(pipeline._stored_caption_mismatch(self.db, v), bad)
                get.assert_called_once_with(vid, limit=120)

    def test_reverse_translation(self):
        self.store("en", timed(en=True), title="记录一座海岛的变迁", platform="local")
        self.assertIn("coastline", cli.read_transcript(self.cfg, "en")["lines"][0])
        self.assertTrue(search_sources(self.cfg, ["coastline"])["results"][0]["possible_translation"])

    def test_time_is_not_a_universal_waiver(self):
        for v in (
            self.store("same", timed(), title="家庭厨房锅具选购指南"),
            self.store("mixed", timed(), title="每周科技节目 Camera Workshop"),
            self.store("bili", timed(), platform="bilibili"),
            self.store("unknown", timed(), duration=0),
            self.store("short", timed(5), duration=15000),
            self.store("cut", timed(), duration=47000),
            self.store("other", timed(), duration=300000),
        ):
            self.assertTrue(pipeline._stored_caption_mismatch(self.db, v), v["id"])
            with self.assertRaises(Video2AgentError) as err:
                cli.read_transcript(self.cfg, v["id"])
            self.assertEqual(err.exception.code, "E_CAPTION_CONTENT_MISMATCH")
        self.assertEqual(pipeline.search(self.cfg, "海岸线")["results"], [])
        self.assertEqual(search_sources(self.cfg, ["海岸线"])["results"], [])

    def test_repeated_labels_and_large_gaps_are_not_proof(self):
        segs = timed()
        self.assertFalse(different_caption_scripts(TITLE, [segs[0]] * 12))
        self.assertTrue(pipeline._stored_caption_mismatch(self.db, self.store("gaps", segs[:8]+segs[-1:])))
        late = self.store("late", segs[9:])
        self.assertTrue(pipeline._stored_caption_mismatch(self.db, late))

    def test_platform_trust_and_noncaption_paths_are_unchanged(self):
        for ep in ("wbi", "youtube"):
            video = self.store(ep, timed(), title="家庭厨房锅具选购指南", track=dict(endpoint=ep))
            with patch.object(self.db, "get_segments", side_effect=AssertionError):
                self.assertFalse(pipeline._stored_caption_mismatch(self.db, video))
        video["meta"]["analysis_metrics"] = {"transcript_source": "asr"}
        self.assertFalse(pipeline._stored_caption_mismatch(self.db, video))

    def test_a_lone_final_cue_cannot_make_up_for_missing_middle(self):
        cues = timed(120) + [timed(1200)[-1]]
        v = self.store("gap", cues, duration=3600000)
        self.assertTrue(pipeline._stored_caption_mismatch(self.db, v))
        self.assertTrue(pipeline._caption_mismatch(cues, v, 3600000))

    def test_overlapping_last_cue_uses_furthest_end_on_ingest_and_on_read(self):
        cues = timed(150)
        cues[-2]["end_ms"] = 500000
        v = self.store("overlap", cues, duration=500000)
        self.assertFalse(pipeline._stored_caption_mismatch(self.db, v))
        self.assertFalse(pipeline._caption_mismatch(cues, v, 500000))

    def test_distinctive_short_title_and_incidental_word_with_bad_clock(self):
        cues = timed()
        for title in ("Organizing workshops", TITLE):
            v = self.store(title.split()[0], cues, title=title, duration=90000)
            self.assertTrue(pipeline._stored_caption_mismatch(self.db, v))
        cues[1]["text"] += " coastline"
        v = self.store("one", cues, duration=90000)
        self.assertTrue(pipeline._stored_caption_mismatch(self.db, v))
        v["warnings"] = [{"code": "PARTIAL_CAPTIONS_RETAINED"}]
        self.assertFalse(pipeline._stored_caption_mismatch(self.db, v))

    def test_one_translation_notice_across_videos_and_none_on_unrelated_hits(self):
        for vid in ("a", "b"):
            self.store(vid, timed())
        self.store("c", timed(en=True))
        result = search_sources(self.cfg, ["海岸线"])
        self.assertEqual({r["video_id"] for r in result["results"]}, {"a", "b"})
        self.assertEqual([w["code"] for w in result["warnings"]], ["POSSIBLE_TRANSLATION"])
        other = search_sources(self.cfg, ["coastline"])
        self.assertEqual({r["video_id"] for r in other["results"]}, {"c"})
        self.assertNotIn("POSSIBLE_TRANSLATION", str(other))

    def test_clock_rounding_and_missing_runtime(self):
        cues = timed()
        for duration, bad in ((59500, False), (59499, True), (60000, False), (0, True)):
            with self.subTest(duration=duration):
                v = self.store("case"+str(duration), cues, duration=duration)
                self.assertEqual(pipeline._stored_caption_mismatch(self.db, v), bad)
