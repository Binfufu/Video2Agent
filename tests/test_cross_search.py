"""Cross-source search keeps each result tied to one indexed moment."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from video2agent.cli import _compact_search, main
from video2agent.config import load_config
from video2agent.cross_search import search_sources
from video2agent.db import Database
from video2agent.mcp_server import McpServer
from video2agent.text import tokens_for_search
from video2agent.util import Video2AgentError


class SourceSearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = load_config(Path(tmp.name))
        self.db = Database(self.cfg.db_path)
        self.addCleanup(self.db.close)
        self.server = McpServer(home=str(self.cfg.home))

    def insert(self, vid, lines, *, uri=None, author="Studio", status="ready", source="caption", title=None):
        self.db.upsert_video(dict(id=vid, status=status, source_uri=uri or "local:/private/input.mp4",
                                  title=title or vid, source_kind="url" if uri else "local",
                                  meta_json=json.dumps(dict(uploader=author, upload_date="20260120")),
                                  duration_ms=1_000_000))
        cues = []
        for i, text in enumerate(lines):
            txt, speaker = text if isinstance(text, tuple) else (text, None)
            cues.append(dict(start_ms=1000*i, end_ms=1000*i+900, source=source,
                             text=txt, tokens=tokens_for_search(txt), speaker=speaker))
        self.db.insert_segments(vid, cues)

    def search(self, *terms, **kwargs):
        return search_sources(self.cfg, list(terms), **kwargs)

    def test_pre_limit_ready_window_and_distinct_sources(self):
        self.insert("bad", ["copper"]*500, status="failed")
        self.insert("new", ["copper"]*500, status="analyzing")
        self.insert("first", ["copper"]*500)
        self.insert("other", ["precious clay"]*270 + ["a trace of copper remains in the clay"])
        out = self.search("copper", start_ms=270000, per_video=1, limit=2)
        self.assertEqual({r["video_id"] for r in out["results"]}, {"first", "other"})
        self.assertEqual(out["coverage"]["ready"], 2)
        self.assertTrue(all(r["timecode"] >= "00:04:30" for r in out["results"]))
        self.assertNotIn("private", str(out))

    def test_adjacent_context_never_changes_speaker_or_exceeds_filter(self):
        self.insert("one", ["copper oxide coating"])
        self.insert("two", [("off topic", "A"), ("copper oxide", "B"), ("then coating", "B"),
                            ("later step", "B"), ("other voice", "A")])
        out = self.search("copper oxide coating", per_video=1, end_ms=2800)
        texts = {r["video_id"]: r["snippet"] for r in out["results"]}
        self.assertEqual(texts, {"one": "copper oxide coating", "two": "copper oxide then coating"})
        self.assertEqual(next(r for r in out["results"] if r["video_id"] == "two")["end_timecode"], "00:00:02.900")

    def test_spaced_terms_and_same_source_quota(self):
        self.insert("a", ["不需要实习，求职。"]*30)
        self.insert("b", ["先实习", "再谈求职"])
        out = self.search("实习 求职", per_video=1)
        self.assertCountEqual([r["video_id"] for r in out["results"]], ["a", "b"])
        self.assertTrue(all(r["source"] == "caption" and not r.get("partial_match") for r in out["results"]))

    def test_exclusion_does_not_widen_scope(self):
        self.insert("allowed", ["coffee"])
        self.insert("private", ["copper"])
        self.insert("void", ["copper"], status="analyzing")
        self.assertFalse(self.search("copper", video_ids=["allowed"])["results"])
        out = self.search("copper", video_ids=["void", "missing"])
        self.assertFalse(out["results"])
        self.assertEqual([v["reason"] for v in out["unavailable"]], ["not_ready", "not_indexed"])
        for args in [dict(video_ids=[]), dict(video_ids=[""]), dict(video_ids=["a"]*31), dict(per_video=0),
                     dict(per_video=True), dict(per_video=6), dict(uploader=" "), dict(modalities=["video_meta"]),
                     dict(collection=""), dict(start_ms=100, end_ms=50)]:
            with self.subTest(args=args), self.assertRaises(Video2AgentError):
                self.search("copper", **args)

    def test_author_collection_and_source_filters_apply_before_ranking(self):
        self.insert("a", ["copper"]*500, author="Other")
        self.insert("b", ["a trace of copper"], author="Studio")
        self.insert("c", ["copper"], author="Studio", source="cloud_asr")
        for vid in ("a", "b", "c"):
            self.db.add_to_collection("test", vid)
        out = self.search("copper", collection="test", uploader="STUDIO", modalities=["asr"])
        self.assertEqual([x["video_id"] for x in out["results"]], ["c"])
        self.assertEqual(out["coverage"]["speech"], 1)
        self.assertFalse(self.search("copper", collection="absent")["results"])
        self.assertFalse(self.search("copper", uploader="Stud")["results"])

    def test_existing_mode_never_drops_explicit_scope(self):
        from video2agent.pipeline import search

        self.insert("vid_yes", ["copper alloy"])
        self.insert("vid_no", ["copper alloy"])
        self.db.add_to_collection("studio", "vid_yes")
        for field in ("collection", "video_id"):
            for blank in ("", " ", None):
                with self.subTest(field=field, blank=blank), self.assertRaises(Video2AgentError):
                    self.server._tool_search({"query": "copper", field: blank})
            with self.assertRaises(Video2AgentError):
                search(self.cfg, "copper", **{field: "  "})
        for vid in ("vid_yes", "vid_no"):
            res = self.server._tool_search(dict(query="copper", video_id=vid, collection="studio"))
            payload = json.loads(res["content"][0]["text"])
            if vid == "vid_yes":
                self.assertEqual([r["video_id"] for r in payload["results"]], [vid])
            else:
                self.assertFalse(payload["results"])
                self.assertIn("VIDEO_OUTSIDE_COLLECTION", [w["code"] for w in payload["warnings"]])
        buf = io.StringIO()
        with redirect_stdout(buf):
            result = main(["search", "copper", "--home", str(self.cfg.home), "--video", "", "--json"])
        self.assertNotEqual(result, 0)
        self.assertNotIn("vid_yes", buf.getvalue())

    def test_no_title_as_speech_and_no_registration(self):
        self.insert("a", [], title="copper")
        out = self.search("copper", video_ids=["a"])
        self.assertFalse(out["results"])
        self.assertEqual(out["unavailable"], [{"video_id": "a", "reason": "no_indexed_text"}])
        self.assertEqual(out["warnings"][0]["code"], "NO_INDEXED_TEXT")
        self.insert("b", ["something else"], title="copper")
        self.assertEqual(self.search("copper", video_ids=["b"])["warnings"][0]["code"], "NO_MATCH")
        self.assertFalse(self.db.list_jobs())

    def test_hit_links_keep_parts_and_drop_tracking(self):
        url = "https://www.bilibili.com/video/BV1xx411c7mD/"
        self.insert("vid_one", ["copper"], uri=url)
        self.insert("vid_two", ["nothing", "unrelated", "copper"], uri=url+"?p=2")
        self.insert("vid_y", ["copper"], uri="https://www.youtube.com/watch?v=abcdefghijk&feature=tracking&t=9")
        two = self.search("copper", video_ids=[url+"?p=2&share=x"], start_ms=2000)
        self.assertEqual([r["url"] for r in two["results"]], [url+"?p=2&t=2"])
        self.assertEqual(two["results"][0]["published_at"], "2026-01-20")
        self.assertFalse(self.search("copper", video_ids=[url+"?p=3"])["results"])
        self.assertEqual(self.search("copper", video_ids=["BV1xx411c7mD"])["results"][0]["video_id"], "vid_one")
        self.assertEqual(self.search("copper", video_ids=["vid_y"])["results"][0]["url"],
                         "https://www.youtube.com/watch?v=abcdefghijk&t=0")

    def test_ocr_filters_and_source_state(self):
        self.insert("bad", [], status="failed")
        self.insert("ok", ["nothing here"])
        for vid in ["ok", "bad"]:
            self.db.insert_ocr_tracks(vid, [dict(start_ms=i*3000, end_ms=i*3000+50, text="copper",
                                                tokens="copper", confidence=.67) for i in range(320)])
        result = self.search("copper", start_ms=902999, modalities=["ocr"], per_video=1)["results"]
        self.assertEqual(len(result), 1)
        self.assertEqual((result[0]["video_id"], result[0]["source"], result[0]["confidence"]),
                         ("ok", "ocr_track", .67))
        self.assertGreaterEqual(result[0]["timecode"], "00:15:03")
        self.assertFalse(self.search("copper", modalities=["caption"])["results"])

    def test_scope_cap_and_unprocessed_queries(self):
        self.insert("a", ["copper"])
        self.insert("b", ["zinc"])
        with patch("video2agent.pipeline.SEARCH_TARGET_LIMIT", 1):
            out = self.search("zinc", "zinc", "a1", "a2", "a3", "a4", "a5", "a6", "a7", "a8")
        self.assertEqual(out["unsearched_queries"], ["a8"])
        self.assertIn("SEARCH_TARGETS_CAPPED", [w["code"] for w in out["warnings"]])
        self.assertIn("b", [r["video_id"] for r in out["results"]])

    def test_cross_query_suppresses_known_bad_captions(self):
        self.insert("vid_bad", ["copper"])
        with patch("video2agent.pipeline._stored_caption_mismatch", return_value=True):
            out = self.search("copper")
        self.assertEqual(out["caption_mismatch"], ["vid_bad"])
        self.assertFalse(out["results"])

    def test_mcp_and_shell_agree(self):
        self.insert("vid_one", ["copper", "coating"])
        self.insert("vid_two", ["copper oxide"])
        reply = self.server._tool_search(dict(query="copper", queries=["oxide"], per_video=1,
                                              video_ids=["vid_one", "vid_two"]))
        out = json.loads(reply["content"][0]["text"])
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(main(["search", "copper", "--queries", "oxide", "--home", str(self.cfg.home),
                                   "--per-video", "1", "--video-ids", "vid_one", "vid_two", "--json", "--compact"]), 0)
        self.assertEqual(json.loads(buf.getvalue()), out)
        self.assertEqual(len(out["results"]), 2)
        with self.assertRaises(Video2AgentError):
            self.server._tool_search(dict(query="x", video_ids=[], video_id="vid_one"))

    def test_scoped_followup_never_widens_even_with_an_inherited_quota(self):
        self.insert("vid_main", ["copper"])
        self.insert("vid_distractor", ["copper"])
        request = dict(query="copper", video_id="vid_main", per_video=5, uploader="Studio")
        out = json.loads(self.server._tool_search(request)["content"][0]["text"])
        self.assertEqual([x["video_id"] for x in out["results"]], ["vid_main"])
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(main(["search", "copper", "--video", "vid_main", "--per-video", "5",
                                   "--uploader", "Studio", "--home", str(self.cfg.home), "--json"]), 0)
        self.assertEqual(out, json.loads(buf.getvalue()))
        for text in ("", "   ", None, False):
            with self.subTest(video_id=text), self.assertRaises(Video2AgentError):
                self.server._tool_search(dict(request, video_id=text))
        other = json.loads(self.server._tool_search(dict(request, uploader="Elsewhere"))["content"][0]["text"])
        self.assertFalse(other["results"])
        self.assertEqual(other["unavailable"], [{"video_id": "vid_main", "reason": "outside_scope"}])

    def test_speech_is_a_transcript_alias_not_ocr_or_metadata(self):
        self.insert("vid_main", ["copper"])
        self.insert("vid_voice", ["copper"], source="asr")
        self.insert("vid_image", ["no metal"], title="copper")
        self.db.insert_ocr_tracks("vid_image", [dict(start_ms=1, end_ms=2, tokens="copper", text="copper")])
        for opt in ({}, {"per_video": 2}):
            with self.subTest(opt=opt):
                data = self.server._tool_search(dict(query="copper", modalities=["speech"], **opt))
                self.assertEqual({r["video_id"] for r in json.loads(data["content"][0]["text"])["results"]},
                                 {"vid_main", "vid_voice"})
        with self.assertRaises(Video2AgentError):
            self.server._tool_search(dict(query="copper", modalities=["unknown"]))

    def test_long_cue_excerpt_contains_a_visible_matching_term(self):
        self.insert("vid_long", ["preamble " * 120 + "zoom copper"])
        result = self.search("oxidized copper")["results"]
        self.assertIn("copper", result[0]["snippet"])
        self.assertTrue(result[0]["partial_match"])
        self.assertLessEqual(len(result[0]["snippet"]), 302)

    def test_timecode_alone_never_returns_unrelated_numbers(self):
        self.insert("number", ["drop 10 to 0"])
        with self.assertRaises(Video2AgentError):
            self.search("00:10:00")

    def test_human_output_handles_empty_index_and_missing_reference(self):
        self.insert("vid_empty", [], title="copper")
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(main(["search", "copper", "--video-ids", "vid_empty", "vid_unknown",
                                   "--home", str(self.cfg.home)]), 0)
        self.assertIn("vid_empty", buf.getvalue())
        self.assertIn("第 2 条", buf.getvalue())

    def test_compact_merged_variants_keep_time_and_reason(self):
        row = dict(video_id="vid", timecode="00:00:07", end_timecode="00:00:10", matched_queries=["copper"],
                   source="caption", snippet="copper", why="repeated", citation="repeated", start_ms=7000)
        out = _compact_search(dict(queries=["copper"], results=[row]))
        self.assertEqual(set(out["results"][0]), {"video_id", "timecode", "end_timecode", "source", "snippet", "matched_queries"})
