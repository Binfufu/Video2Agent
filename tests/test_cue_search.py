import json
import tempfile
import unittest
from pathlib import Path

from video2agent.config import Config
from video2agent.db import Database
from video2agent.mcp_server import McpServer
from video2agent.pipeline import search, search_queries
from video2agent.text import tokens_for_search


class CueSearchTests(unittest.TestCase):
    def setUp(self):
        self.cfg = Config(Path(self.enterContext(tempfile.TemporaryDirectory())))

    def add(self, video, rows, status="ready"):
        with Database(self.cfg.db_path) as db:
            db.upsert_video({"id": video, "source_kind": "local", "source_uri": video + ".mp4",
                             "title": "Lecture", "duration_ms": 90000, "status": status})
            db.insert_segments(video, [
                {"start_ms": t, "end_ms": t + 2000, "text": text, "source": source,
                 "confidence": score, "speaker": speaker, "tokens": tokens_for_search(text)}
                for t, text, source, score, speaker in rows
            ])

    def test_split_term_beats_repeated_fragments_and_keeps_both_cue_times(self):
        self.add("lesson", [(0, "The cortex", "caption", 1.0, "A"),
                            (3000, "primary somatosensory", "caption", 0.9, "A"),
                            (30000, "This is the primary", "caption", 0.94, "B"),
                            (32200, "somatosensory cortex.", "caption", 0.78, "B")])
        query = "primary somatosensory cortex"
        r = search(self.cfg, query, limit=1)["results"][0]
        self.assertEqual((r["start_ms"], r["end_ms"]), (30000, 34200))
        self.assertEqual(r["confidence"], 0.78)
        self.assertEqual(r["matched_terms"], [query])
        self.assertIn(query, r["snippet"])
        self.assertIn("字幕", r["why"])
        self.assertEqual(r["end_timecode"], "00:00:34.200")
        self.assertFalse(any(h["start_ms"] == 32200 for h in search(self.cfg, query)["results"]))
        for window in (dict(end_ms=31999), dict(start_ms=32100)):
            self.assertFalse(any(query in h["snippet"] for h in search(self.cfg, query, **window)["results"]))
        self.assertFalse(search(self.cfg, query, modalities=["ocr"])["results"])
        self.assertFalse(search(self.cfg, query, visual_types=["table_like"])["results"])

    def test_cjk_term_in_multi_query_and_scope(self):
        self.add("lesson", [(20000, "图里显示的是磁共振", "asr", None, None),
                            (22000, "成像示意图", "asr", 0.8, None)])
        self.add("stale", [(0, "磁共振", "caption", 1.0, None), (2000, "成像", "caption", 1.0, None)], "failed")
        result = search_queries(self.cfg, ["磁共振成像", "MRI"], limit=2)
        hit = result["results"][0]
        self.assertIn("磁共振成像", hit["snippet"])
        self.assertIsNone(hit["confidence"])
        self.assertEqual({r["video_id"] for r in result["results"]}, {"lesson"})
        self.assertFalse(search(self.cfg, "磁共振成像", modalities=["caption"])["results"])

    def test_mcp_compact_can_replay_both_original_cues(self):
        self.add("lesson", [(9000, "This is the visual", "caption", 0.9, "A"),
                            (11000, "cortex.", "caption", 0.9, "A")])
        server = McpServer(home=str(self.cfg.home))
        self.addCleanup(server.close)
        result = server._tool_search({"video_id": "lesson", "query": "visual cortex"})
        hit = json.loads(result["content"][-1]["text"])["results"][0]
        replay = server._tool_evidence({"video_id": hit["video_id"], "start": hit["timecode"],
                                        "end": hit["end_timecode"], "images": 0})
        rows = json.loads(replay["content"][-1]["text"])["transcript"]
        self.assertEqual([r["text"] for r in rows], ["This is the visual", "cortex."])

    def test_visual_query_uses_window_even_without_matching_speech(self):
        self.add("lesson", [(i * 3000, "Revenue rose", "caption", 1.0, None) for i in range(12)])
        with Database(self.cfg.db_path) as db:
            db.insert_visual_segments("lesson", [
                dict(start_ms=i * 3000, end_ms=i * 3000 + 2000, label="table_like", score=1)
                for i in range(12)])
        for q in ("table", "表格"):
            hits = search(self.cfg, q, modalities=["visual"], start_ms=31000, end_ms=32000)["results"]
            self.assertEqual([r["start_ms"] for r in hits], [30000])
        self.assertFalse(search(self.cfg, "table unicorn", modalities=["visual"])["results"])

    def test_visual_filter_before_fulltext_limit_for_transcript_and_ocr(self):
        self.add("lesson", [(i * 3000, f"cortex chapter {i}", "caption", 1.0, None) for i in range(260)])
        with Database(self.cfg.db_path) as db:
            db.conn.execute("UPDATE videos SET duration_ms=800000 WHERE id='lesson'")
            db.insert_ocr_tracks("lesson", [
                dict(start_ms=i * 3000, end_ms=i * 3000 + 2000, text=f"cortex chapter {i}",
                     tokens=tokens_for_search(f"cortex chapter {i}")) for i in range(260)])
            db.insert_visual_segments("lesson", [
                dict(start_ms=t, end_ms=t + 2000, label="table_like", score=1) for t in (0, 750000)])
        for branch in ("transcript", "ocr"):
            for vid in (None, "lesson"):
                hits = search(self.cfg, "cortex", video_id=vid, modalities=[branch],
                              visual_types=["table_like"])["results"]
                self.assertEqual({r["start_ms"] for r in hits}, {0, 750000})
                self.assertEqual({r["title"] for r in hits}, {"Lecture"})

    def test_timestamp_ocr_filters_before_taking_nearest_rows(self):
        self.add("lesson", [])
        with Database(self.cfg.db_path) as db:
            db.insert_ocr_tracks("lesson", [
                dict(start_ms=t, end_ms=t + 100, text=f"row {t}") for t in range(11300, 12100, 100)])
            db.insert_visual_segments("lesson", [
                dict(start_ms=12000, end_ms=13000, label="table_like", score=1)])
        hits = search(self.cfg, "00:00:12", video_id="lesson", modalities=["ocr"],
                      visual_types=["table_like"])["results"]
        self.assertEqual([r["start_ms"] for r in hits], [12000])

    def test_nested_visual_intervals_and_touching_edges(self):
        self.add("lesson", [(t, f"cortex chapter {t}", "caption", 1.0, None)
                            for t in (0, 2000, 6000, 8000, 12000)])
        with Database(self.cfg.db_path) as db:
            db.insert_visual_segments("lesson", [
                dict(start_ms=a, end_ms=b, label=label, score=1)
                for a, b, label in [(2000, 8000, "table_like"), (3000, 4000, "table_like"),
                                    (12000, 13000, "slide_like")]])
        for vid in ("lesson", None):
            for labels, expected in [(["table_like"], {2000, 6000}), (["slide_like"], {12000}),
                                     (["table_like", "slide_like"], {2000, 6000, 12000})]:
                hits = search(self.cfg, "cortex", video_id=vid, modalities=["caption"],
                              visual_types=labels)["results"]
                self.assertEqual({r["start_ms"] for r in hits}, expected)

    def test_visual_filter_applies_before_fallback_limits(self):
        self.add("lesson", [(i * 3000, "Lecture 42 Q K V", "caption", 0.9, "A") for i in range(22)])
        with Database(self.cfg.db_path) as db:
            db.insert_visual_segments("lesson", [dict(start_ms=63000, end_ms=65000, label="table_like", score=1)])
        for q in ("Lecture", "42", "Q K V"):
            with self.subTest(query=q):
                hits = search(self.cfg, q, visual_types=["table_like"], limit=1)["results"]
                self.assertEqual([r["start_ms"] for r in hits], [63000])
                self.assertFalse(search(self.cfg, q, visual_types=["diagram"])["results"])

    def test_no_skipping_short_intervening_cue_or_merging_numbers(self):
        self.add("lesson", [(0, "visual", "caption", 0.9, "A"),
                            (2200, "cortex", "caption", 0.9, "A"),
                            (6000, "item 12", "caption", 0.9, "A"),
                            (8000, "34", "caption", 0.9, "A")])
        with Database(self.cfg.db_path) as db:
            db.insert_segments("lesson", [dict(start_ms=2000, end_ms=2200, text="no", source="caption",
                                               speaker="B", tokens=tokens_for_search("no"))])
        for q in ("visual cortex", "item 1234", "00:00:01 visual cortex"):
            self.assertFalse(any("end_timecode" in r for r in search(self.cfg, q)["results"]))

    def test_complementary_keywords_keep_intervening_caveat_and_are_not_a_quote(self):
        self.add("lesson", [(0, "The visual cortex", "caption", 0.92, "A"),
                            (2000, "does not", "caption", 0.67, "A"),
                            (4000, "explain the illusion.", "caption", 0.8, "A")])
        query = "illusion visual cortex"
        hit, = search(self.cfg, query)["results"]
        self.assertEqual(hit["snippet"], "The visual cortex does not explain the illusion.")
        self.assertEqual(hit["matched_terms"], [])
        self.assertEqual(hit["confidence"], 0.67)
        self.assertIn("关键词", hit["why"])
        self.assertEqual(hit["end_timecode"], "00:00:06.000")
        self.assertFalse(any("end_timecode" in h for h in search(self.cfg, query, end_ms=3999)["results"]))

    def test_keyword_context_is_bounded_and_never_combines_tracks_or_speakers(self):
        for i, (source, speaker, t) in enumerate([("asr", "A", 2000), ("caption", "B", 2000),
                                                 ("caption", "A", 2600)]):
            self.add(str(i), [(0, "The visual cortex", "caption", 0.9, "A"),
                              (t, "perceives an illusion", source, 0.9, speaker)])
        self.add("long", [(n * 2000, word, "caption", 1, "A")
                          for n, word in enumerate(["visual cortex", "in", "our", "next", "illusion"])])
        self.add("exact", [(0, "visual cortex illusion", "caption", 0.9, "A")])
        for vid in ("0", "1", "2", "long", None):
            hits = search(self.cfg, "illusion visual cortex", video_id=vid)["results"]
            self.assertFalse(any("end_timecode" in h for h in hits))
        self.add("units", [(0, "visual cortex", "caption", 0.9, "A"),
                           (2000, "perceives an illusion", "caption", 0.9, "A")])
        for query in ("illusion visual cortex 12", "visual illusion", "illusion visual cortex experiment"):
            hits = search(self.cfg, query, video_id="units")["results"]
            self.assertFalse(any("end_timecode" in h for h in hits))

    def test_no_invented_phrase_across_session_source_or_speaker(self):
        self.add("left", [(0, "visual", "caption", 1.0, "A")])
        self.add("right", [(2000, "cortex", "caption", 1.0, "A")])
        self.add("lesson", [(0, "visual", "caption", 1.0, "A"),
                            (2000, "cortex", "caption", 1.0, "B"),
                            (6000, "visual", "asr", 0.9, "B"),
                            (8000, "cortex", "caption", 0.9, "B"),
                            (11000, "visual", "asr", 0.9, None),
                            (14000, "cortex", "asr", 0.9, None),
                            (18000, "audiovisual", "caption", 1.0, "A"),
                            (20000, "cortex", "caption", 1.0, "A")])
        hits = search(self.cfg, "visual cortex", limit=20)["results"]
        self.assertTrue(hits)
        self.assertTrue(all(r["end_ms"] - r["start_ms"] == 2000 for r in hits))
