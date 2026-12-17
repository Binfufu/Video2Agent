import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from video2agent import pipeline, review
from video2agent.config import load_config
from video2agent.db import Database
from video2agent.digest import digest
from video2agent.long_video import landmarks, preview_times, timeline, transcript_gaps
from video2agent.mcp_server import McpServer
from video2agent.text import tokens_for_search
from video2agent.util import Video2AgentError

VID = "vid_long_preview"


def fake_batch(source, times, out_dir, **kwargs):
    paths = {}
    for i, t in enumerate(times):
        p = Path(out_dir) / f"{kwargs.get('prefix', 'frame')}_{t}.jpg"
        Image.new("RGB", (90, 60), (20, i * 9, 80)).save(p)
        paths[t] = p
    return paths


class LongVideoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = load_config(Path(tmp.name))
        self.source = self.cfg.home / "long.mp4"
        self.source.write_bytes(b"original")
        self.rows = [
            {"start_ms": i * 10_000, "end_ms": i * 10_000 + 4000,
             "text": f"Speaker {i} explains the next step."}
            for i in range(120)
        ]
        self.rows[-1]["text"] = "结尾介绍独特的花园喷泉"
        with Database(self.cfg.db_path) as db:
            db.upsert_video({
                "id": VID, "source_kind": "local", "source_uri": str(self.source),
                "source_path": str(self.source), "source_size": 8, "duration_ms": 1_200_000,
                "status": "ready", "analysis_version": "0.7",
                "meta_json": json.dumps({"media_index_pending": True, "analysis_metrics": {"transcript_source": "asr"}}),
            })
            db.insert_segments(VID, self.rows)

    def test_bounded_preview_covers_time_even_without_speech(self):
        for segs in ([], self.rows):
            times = preview_times(1_200_000, segs, 16)
            self.assertEqual([t // 50_000 for t in times], list(range(24)))
        self.assertFalse(landmarks([], 0, 5000, 4))
        self.assertFalse(timeline(self.rows, 0, 1_200_000, 30))
        lines = timeline(self.rows, 400_000, 1_200_000, 1600)
        self.assertLessEqual(sum(map(len, lines)), 1600)
        self.assertIn("花园喷泉", lines[-1])
        self.assertEqual(landmarks(self.rows[:1] * 20, 0, 1200, 10), self.rows[:1])

    def test_mcp_digest_keeps_cursor_and_full_index_optional(self):
        with (
            patch.object(pipeline, "_analyze", side_effect=AssertionError("full scan")),
            patch("video2agent.media.extract_frames_batch", side_effect=fake_batch),
            patch("video2agent.digest._cached_audio_profile", side_effect=AssertionError("second ASR pass")),
        ):
            result = McpServer(home=self.cfg.home)._tool_digest({"video_id": VID, "max_chars": 1600})
        self.assertFalse(result["isError"])
        self.assertEqual(sum(x["type"] == "image" for x in result["content"]), 1)
        data = json.loads(result["content"][-1]["text"])
        self.assertFalse(data["scene_cuts"]["indexed"])
        self.assertEqual(data["audio"]["source"], "transcript")
        self.assertEqual(data["visual_navigation"]["step_seconds"], 360)
        self.assertNotIn("silence_ratio", data["audio"])
        self.assertEqual(len(data["keyframes"]), 9)
        self.assertIn("花园喷泉", data["later_transcript_samples"][-1])
        self.assertEqual(data["next_start_ms"], len(data["transcript"]) * 10_000)
        directory = self.cfg.derived_dir / VID / "frames"
        self.assertEqual(len(list(directory.iterdir())), 1)
        with patch.object(pipeline, "_analyze") as scan:
            pipeline.ensure_media_ready(self.cfg, VID, need_index=True)
        self.assertTrue(scan.call_args.kwargs["need_index"])

    def test_sheet_captions_and_cache_identity(self):
        with (
            patch.object(pipeline, "_analyze", side_effect=AssertionError("full scan")),
            patch.object(pipeline, "extract_frames_batch", side_effect=fake_batch),
        ):
            first = pipeline.frames(self.cfg, VID, at_list_ms=[0, 12_000, 18_000], sheet=True)
            second = pipeline.frames(self.cfg, VID, at_list_ms=[0, 10_000, 18_000], sheet=True)
            independent = pipeline.frames(self.cfg, VID, at_list_ms=[0, 12_000])
        self.assertNotEqual(first["sheet"], second["sheet"])
        self.assertIn("Speaker 1", first["sheet_tiles"][1]["transcript_excerpt"])
        self.assertNotIn("transcript_excerpt", first["sheet_tiles"][2])
        self.assertEqual(len(list((self.cfg.derived_dir / VID / "frames").iterdir())), 4)
        self.assertTrue(all(Path(im["path"]).is_file() for im in independent["images"]))

    def test_mcp_compare_events_at_edges_and_overlaps(self):
        with patch.object(pipeline, "extract_frames_batch", side_effect=fake_batch) as batch:
            result = McpServer(home=self.cfg.home)._tool_frames({
                "video_id": VID, "at": "1199,0,1,2", "around": 1,
            })
        self.assertEqual(sum(x["type"] == "image" for x in result["content"]), 1)
        data = json.loads(result["content"][-1]["text"])
        expected = [0, 1000, 2000, 3000, 1198000, 1199000, 1199800]
        self.assertEqual(batch.call_count, 1)
        self.assertEqual(batch.call_args.args[1], expected)
        self.assertEqual([s["t_ms"] for s in data["sheet_tiles"]], expected)
        self.assertEqual(data["anchors_ms"], [0, 1000, 2000, 1199000])

    def test_review_reuses_supported_claims_and_batches_doubts(self):
        checks = [
            {"id": "label", "at": "00:10,00:11", "answers": ["blue", "red"]},
            {"id": "count", "at": "10s", "answers": ["2", "2"], "uncertain": True},
            {"id": "sure", "at": "4", "answers": ["2", "2"]},
            {"id": "edge", "at": "1200"},
        ]
        with patch.object(pipeline, "extract_frames_batch", side_effect=fake_batch) as batch:
            result = McpServer(home=self.cfg.home)._tool_frames({"video_id": VID, "checks": checks})
        self.assertEqual(sum(b["type"] == "image" for b in result["content"]), 1)
        text = result["content"][-1]["text"]
        self.assertNotIn("blue", text)
        data = json.loads(text)
        self.assertEqual(batch.call_count, 1)
        self.assertEqual(batch.call_args.args[1], [9000, 10000, 11000, 12000, 1198800, 1199800])
        self.assertEqual([tile["tile"] for tile in data["sheet_tiles"]], [1, 2, 3, 4, 5, 6])
        self.assertEqual(data["review"][0]["tiles"], [1, 2, 3, 4])
        self.assertEqual(data["review"][1]["tiles"], [1, 2, 3])
        self.assertEqual(data["review"][2]["action"], "reuse")
        self.assertEqual(data["review"][3]["tiles"], [5, 6])

    def test_review_no_decode_without_located_doubt(self):
        with patch.object(pipeline, "ensure_media_ready", side_effect=AssertionError):
            data = pipeline.frames(self.cfg, VID, checks=[
                {"at": "10", "answers": ["a", "a"]}, {"answers": ["b", "b"]},
                {"at": "8,1201", "answers": ["1", "2"]},
            ])
        self.assertEqual([r["action"] for r in data["review"]], ["reuse", "locate", "locate"])
        self.assertEqual(data["images"], [])

    def test_review_can_locate_a_literal_cue_without_treating_it_as_proof(self):
        with Database(self.cfg.db_path) as db:
            db.replace_segments(VID, [dict(r, tokens=tokens_for_search(r["text"])) for r in self.rows])
        with patch.object(pipeline, "extract_frames_batch", side_effect=fake_batch) as batch:
            data = pipeline.frames(self.cfg, VID, checks=[
                {"cue": "花园喷泉", "answers": ["A", "A"]}, {"cue": "花园喷泉"},
                {"cue": "花园喷泉不存在"}, {"cue": "Speaker 33 explains"},
            ])
        self.assertEqual(data["anchors_ms"], [332000, 1192000])
        self.assertEqual(batch.call_count, 1)
        self.assertEqual([x["cue_hit"] for x in data["review"]], [True, True, False, True])
        self.assertEqual([x["action"] for x in data["review"]], ["inspect", "inspect", "locate", "inspect"])
        with self.assertRaises(Video2AgentError):
            pipeline.frames(self.cfg, VID, checks=[{"cue": str(n)} for n in range(9)])

    def test_review_does_not_claim_to_deliver_an_unreadable_attachment(self):
        with patch.object(pipeline, "extract_frames_batch", side_effect=fake_batch), \
                patch("video2agent.mcp_server._encode_image_block", return_value=None):
            result = McpServer(home=self.cfg.home)._tool_frames({"video_id": VID, "checks": [{"at": "10"}]})
        self.assertTrue(result["isError"])

    def test_review_looks_past_partial_matches_without_changing_supported_times(self):
        def line(t, text):
            return dict(start_ms=t, end_ms=t+100, text=text, tokens=tokens_for_search(text))

        distractors = [line(i * 1000, "silver distant meadow") for i in range(12)]
        exact = line(15000, "silver meadow under clouds and sunshine at the end of the valley")
        with Database(self.cfg.db_path) as db:
            db.replace_segments(VID, [*distractors, exact])
            self.assertEqual(review._find_cue(db, VID, "silver meadow"), {15050})
            db.insert_ocr_tracks(VID, [line(50000, "silver meadow")])
            self.assertEqual(review._find_cue(db, VID, "silver meadow"), {50050})
            db.update_video(VID, status="failed")
            self.assertFalse(review._find_cue(db, VID, "silver meadow"))

    def test_review_ignores_broken_index_links_and_never_searches_another_video(self):
        with Database(self.cfg.db_path) as db:
            db.insert_ocr_tracks(VID, [dict(start_ms=1, end_ms=5, text="sample", tokens="sample")])
            db.conn.execute("UPDATE ocr_fts SET video_id='other' WHERE video_id=?", (VID,))
            self.assertFalse(review._find_cue(db, "other", "sample"))

    def test_review_prioritizes_conflicts_keeps_pairs_and_tracks_missing_tiles(self):
        rows, times = review.plan([
            {"at": "1,2"}, {"at": "3,4", "answers": ["A", "B"]},
            {"at": "5,6", "answers": ["C", "D"]}, {"at": "5,7", "answers": ["?", "?"]},
        ], 10000)
        self.assertEqual(times, [3000, 4000, 5000, 6000, 7000])
        self.assertEqual(rows[0]["action"], "defer")
        data = {"sheet_tiles": [{"t_ms": 3000}]}
        review.annotate(data, rows, 10000)
        self.assertEqual(rows[1]["action"], "partial")
        self.assertEqual(rows[1]["missing_ms"], [2000, 4000, 5000])
        self.assertEqual(rows[2]["action"], "missing")

    def test_review_invalid_inputs_never_decode(self):
        with patch.object(pipeline, "ensure_media_ready", side_effect=AssertionError):
            for invalid in (None, [], [{}] * 33, [{"at": "-1"}], [{"at": "x3s"}],
                            [{"at": "1:60"}], [{"at": "1,2,3"}], [{"at": "1,"}],
                            [{"answers": ["a"]}], [{"id": "x"}, {"id": "x"}],
                            [{"uncertain": "false"}], [{"typo": True}], [{"at": "3", "cue": "a"}]):
                with self.subTest(invalid=invalid), self.assertRaises(Video2AgentError):
                    McpServer(home=self.cfg.home)._tool_frames({"video_id": VID, "checks": invalid})
            for mixed in ({"mode": "ocr"}, {"at": "0"}, {"around": 1}, {"count": 2},
                          {"start": "1", "end": "2"}, {"sampling_mode": "survey"}):
                with self.subTest(mixed=mixed), self.assertRaises(Video2AgentError):
                    McpServer(home=self.cfg.home)._tool_frames({"video_id": VID, "checks": [{"at": "1"}], **mixed})

    def test_mcp_comparison_requires_explicit_bounded_moments(self):
        for invalid in ({"at": "1,2,3,4,5,6"}, {"at": "2", "count": 3},
                        {"at": "1", "around": 0}, {"at": "1", "around": float("nan")},
                        {"at": "2", "around": 31}, {"start": "0", "end": "2"}, {}):
            with self.subTest(invalid=invalid), self.assertRaises(Video2AgentError):
                McpServer(home=self.cfg.home)._tool_frames({"video_id": VID, "around": 1, **invalid})

    def test_mcp_overflow_is_reported_without_more_decoding(self):
        with patch.object(pipeline, "extract_frames_batch", side_effect=fake_batch) as batch:
            result = McpServer(home=self.cfg.home)._tool_frames({
                "video_id": VID, "at": ",".join(map(str, range(18))), "sheet": True,
            })
        data = json.loads(result["content"][-1]["text"])
        self.assertEqual(len(batch.call_args.args[1]), 16)
        self.assertIn("MOMENTS_CAPPED", [w["code"] for w in data["warnings"]])
        self.assertEqual(data["remaining_moments"], 2)

    def test_replaced_source_cannot_be_previewed(self):
        self.source.write_bytes(b"replaced source")
        with self.assertRaises(Video2AgentError) as ctx:
            digest(self.cfg, VID, compact=True)
        self.assertEqual(ctx.exception.code, "E_SOURCE_CHANGED")

    def test_small_sheets_use_more_pixels_and_spread_captions(self):
        with patch.object(pipeline, "extract_frames_batch", side_effect=fake_batch):
            pair = pipeline.frames(self.cfg, VID, at_list_ms=[0, 10_000], sheet=True)
            samples = pipeline.frames(self.cfg, VID, at_list_ms=[i * 10_000 for i in range(14)], sheet=True)
        with Image.open(pair["sheet"]) as im:
            self.assertGreaterEqual(im.width * im.height, 400_000)
            # A larger canvas must actually contain enlarged frames.
            self.assertGreater(im.getpixel((5, 5))[2], 65)
        self.assertEqual(sum("transcript_excerpt" in s for s in samples["sheet_tiles"]), 6)
        self.assertIn("transcript_excerpt", samples["sheet_tiles"][-1])
        with Image.open(samples["sheet"]) as im:
            self.assertLessEqual(max(im.size), 1920)

    def test_survey_is_bounded_and_requires_an_interval(self):
        with self.assertRaises(Video2AgentError):
            McpServer(home=self.cfg.home)._tool_frames({
                "video_id": VID, "start": "0", "end": "30", "at": "1", "sampling_mode": "survey",
            })
        for kwargs in [dict(at_ms=0), dict(start_ms=0, end_ms=600_000),
                       dict(start_ms=0, end_ms=2000, crop=(0, 0, 1, 1))]:
            with self.assertRaises(Video2AgentError) as error:
                pipeline.frames(self.cfg, VID, mode="survey", **kwargs)
            self.assertEqual(error.exception.code, "E_ARGS")

    def test_survey_allows_a_short_tail_only_at_the_end(self):
        with patch.object(pipeline, "_survey_sheet", return_value={"ok": True}) as survey:
            with self.assertRaises(Video2AgentError):
                pipeline.frames(self.cfg, VID, start_ms=0, end_ms=385_000, mode="survey")
            pipeline.frames(self.cfg, VID, start_ms=815_000, end_ms=1_200_000, mode="survey")
        self.assertEqual(survey.call_args.args[-2:], (815_000, 1_200_000))

    def test_coarse_window_distinguishes_range_and_sample_spacing(self):
        with patch.object(pipeline, "extract_frames_batch", side_effect=fake_batch):
            coarse = pipeline.frames(self.cfg, VID, start_ms=0, end_ms=320_000, windows=16)
            fine = pipeline.frames(self.cfg, VID, start_ms=0, end_ms=8000, windows=8)
        self.assertEqual(coarse["largest_sample_gap_ms"], 20_000)
        self.assertIn("survey", coarse["sampling_hint"])
        self.assertNotIn("sampling_hint", fine)

    def test_read_cursor_is_directly_reusable(self):
        from video2agent.cli import read_transcript

        page = read_transcript(self.cfg, VID, max_chars=600)
        cursor = page["next_start_ms"]
        self.assertGreater(cursor, 0)
        self.assertEqual(page["next"], {"start": f"{cursor}ms"})
        rest = read_transcript(self.cfg, VID, **page["next"])
        self.assertEqual(page["lines"] + rest["lines"], read_transcript(self.cfg, VID)["lines"])
        self.assertNotIn("next", rest)

    def test_survey_publishes_actual_timestamps_and_only_one_image(self):
        def sample(source, start, span, count, tmp, home):
            self.assertEqual((start, span, count), (5000, 180_000, 60))
            return list(fake_batch(source, [5020, 5900, 8180, 184990, 185001], tmp).items())

        with patch("video2agent.survey._sample", side_effect=sample), patch.object(
            pipeline, "_analyze", side_effect=AssertionError("full scan")
        ):
            response = McpServer(home=self.cfg.home)._tool_frames({
                "video_id": VID, "start": "5", "end": "185", "sampling_mode": "survey",
            })
        self.assertFalse(response["isError"])
        self.assertEqual(sum(x["type"] == "image" for x in response["content"]), 1)
        result = json.loads(response["content"][-1]["text"])
        self.assertEqual(result["frame_count"], 3)
        self.assertEqual(result["timestamps_ms"], [5900, 8180, 184990])
        self.assertEqual(len(list((self.cfg.derived_dir / VID).rglob("*.jpg"))), 1)

    def test_survey_avoids_fade_and_repeated_shot(self):
        from video2agent.survey import select

        points = []
        for t, color in [(300, "black"), (600, "green"), (1400, "green"), (1600, "red")]:
            path = self.cfg.home / f"{t}.png"
            Image.new("RGB", (80, 45), color).save(path)
            points.append((t, path))
        self.assertEqual([t for t, _ in select(points, 0, 2000, 2)], [600, 1600])

    def test_coarse_survey_recovers_legible_detail_only_in_a_nearby_similar_view(self):
        from video2agent.survey import select

        scene = Image.new("L", (384, 216), 55)
        # Retain structure even in the 16 × 12 view-comparison thumbnail.
        for x in range(0, 384, 64):
            scene.paste(160, (x, 0, x + 32, 216))
        caption = scene.copy()
        for x in range(20, 220, 4):
            caption.paste(245, (x, 160, x + 2, 196))
        plain, titled = self.cfg.home / "plain.png", self.cfg.home / "title.png"
        scene.save(plain)
        caption.save(titled)

        def pick(span, offset):
            middle = span // 120
            return select([(middle, plain), (middle + offset, titled)], 0, span, 60)

        self.assertEqual(pick(180000, 750), [(2250, titled)])
        self.assertEqual(pick(360000, 2000), [(3000, plain)])
        self.assertEqual(pick(60000, 300), [(500, plain)])
        # A cut must not replace the central view just because it has more text.
        caption.point(lambda x: 255 - x).save(titled)
        self.assertEqual(pick(180000, 750), [(1500, plain)])

    def test_coarse_survey_protects_dark_scene_changes(self):
        import numpy as np

        from video2agent.survey import _same_view

        wide = np.zeros((12, 16, 3), dtype=np.float32)
        wide[5:7, 6:10] = 70
        close = np.zeros_like(wide)
        close[2:9, 10:14] = 70
        self.assertLess(np.abs(wide - close).mean(), 15)
        self.assertFalse(_same_view(wide, close))
        self.assertFalse(_same_view(wide, np.zeros_like(wide)))
        self.assertTrue(_same_view(wide, wide + 4))

    def test_survey_reuses_only_intact_frames_for_same_source_and_interval(self):
        from video2agent.util import sha256_file

        with Database(self.cfg.db_path) as db:
            db.update_video(VID, sha256=sha256_file(self.source),
                            source_mtime_ns=self.source.stat().st_mtime_ns)

        def sample(source, start, span, count, tmp, home):
            return list(fake_batch(source, [start + 100, start + 1400], tmp).items())

        def request(start=0):
            return pipeline.frames(self.cfg, VID, start_ms=start, end_ms=3000, mode="survey")

        with patch("video2agent.survey._sample", side_effect=sample) as decode:
            first = request()
            self.assertEqual(first, request())
            self.assertEqual(decode.call_count, 1)
            path = Path(first["sheet"])
            original = path.read_bytes()
            path.write_bytes(original[:-4] + b"oops")
            self.assertEqual(request(), first)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(decode.call_count, 2)
            index, = path.parent.glob("survey_v*.json")
            index.write_text('[[0, 3], "bad"]', encoding="utf8")
            self.assertEqual(request(), first)
            self.assertEqual(decode.call_count, 3)
            self.assertEqual(request(), first)
            self.assertEqual(decode.call_count, 3)
            self.assertNotEqual(request(500)["timestamps_ms"], first["timestamps_ms"])
            self.assertEqual(decode.call_count, 4)
            self.source.write_bytes(b"new source version")
            with self.assertRaises(Video2AgentError) as error:
                request()
            self.assertEqual(error.exception.code, "E_SOURCE_CHANGED")
            self.assertEqual(decode.call_count, 4)

    def test_survey_looks_ahead_without_adding_tiles_or_filling_missing_slots(self):
        from video2agent.survey import select

        points = []
        for t, color in [(100, "blue"), (500, "red"), (1500, "red"), (3500, "green")]:
            path = self.cfg.home / f"{t}.png"
            Image.new("RGB", (80, 45), color).save(path)
            points.append((t, path))
        self.assertEqual([t for t, _ in select(points, 0, 4000, 4)], [100, 1500, 3500])
        self.assertEqual(select(points, 5000, 6000, 4), [])

    def test_survey_reuses_verified_legacy_sheet_on_upgrade(self):
        from video2agent import survey
        from video2agent.util import stable_id

        folder = self.cfg.home
        video = {"sha256": "recording", "source_path": str(self.source)}
        index = survey.index_path(folder, video, 0, 5000)
        self.assertTrue(index.name.startswith("survey_v2_"))
        legacy = index.with_name(index.name.replace("survey_v2_", "survey_v1_"))
        times = [100, 800]
        image = folder / (stable_id("scan", video["sha256"], times) + ".jpg")
        Image.new("RGB", (60, 60), "blue").save(image)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            survey.publish(legacy, times, image, Path(tmp))
        self.assertEqual(survey.cached(index, video["sha256"], 0, 5000), (str(image), times))
        self.assertFalse(index.exists())
        image.write_bytes(b"bad image")
        self.assertIsNone(survey.cached(index, video["sha256"], 0, 5000))

    def test_survey_does_not_cache_unversioned_sources(self):
        def sample(source, start, span, count, tmp, home):
            return list(fake_batch(source, [100, 1400], tmp).items())

        with patch("video2agent.survey._sample", side_effect=sample) as decode:
            for _ in range(2):
                pipeline.frames(self.cfg, VID, start_ms=0, end_ms=3000, mode="survey")
            self.assertEqual(decode.call_count, 2)

    def test_overlapping_segments_are_not_silence(self):
        segments = [{"start_ms": 2000, "end_ms": 6000}, {"start_ms": 4000, "end_ms": 5000},
                    {"start_ms": 13000, "end_ms": 16000}]
        self.assertEqual(transcript_gaps(segments, 20000, 2), [[6000, 13000], [16000, 20000]])

    def test_dense_captions_keep_the_tail_and_bound_tokenization(self):
        rows = [{"start_ms": i * 100, "text": f"speaker {i}"} for i in range(9999)]
        rows[-1]["text"] = "独特的花园喷泉"
        with patch("video2agent.long_video._terms", side_effect=lambda text: set(text.split())) as split:
            picked = landmarks(rows, 0, 1_000_000, 16)
        self.assertLessEqual(split.call_count, 1200)
        self.assertEqual(split.call_args.args[0], rows[-1]["text"])
        self.assertEqual(len(picked), 16)
