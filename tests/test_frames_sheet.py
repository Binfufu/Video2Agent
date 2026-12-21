"""frames --sheet / --windows: one labelled image and an honest coverage report."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from video2agent import cli, pipeline
from video2agent.config import load_config
from video2agent.db import Database
from video2agent.util import Video2AgentError

VID = "vid_sheet_frames"


def fake_extract(_src, t, out, **_kwargs):
    Image.new("RGB", (320, 180), (int(t) % 255, 40, 80)).save(out)


class FramesSheetTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(pipeline, "extract_frames_batch", return_value={}))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = load_config(Path(self.tmp.name))
        self.media = Path(self.tmp.name) / "media.mp4"
        self.media.write_bytes(b"stub")
        db = Database(self.cfg.db_path)
        try:
            db.upsert_video({
                # Ingest stores the resolved path, even when Windows TEMP uses an 8.3 alias.
                "id": VID, "source_kind": "local", "source_uri": str(self.media.resolve()),
                "source_path": str(self.media.resolve()), "title": "sheet", "duration_ms": 60_000,
                "status": "ready", "analysis_version": "0.2",
            })
        finally:
            db.close()

    def test_change_keeps_a_distinct_state_between_repeated_flashes(self):
        def flash(_src, t, out, **_kwargs):
            # White pulses dominate adjacent differences. The small local
            # edit is different from both black and white frames.
            value = 255 if t in {125, 375} else 0
            image = Image.new("L", (320, 192), value)
            if t == 625:
                image.paste(255, (16, 16, 48, 48))
            image.save(out)

        with patch.object(pipeline, "extract_frame", side_effect=flash):
            result = pipeline.frames(self.cfg, VID, start_ms=0, end_ms=875,
                                     fps=8, max_frames=4, mode="change")
        frames = result["images"]
        self.assertEqual([f["t_ms"] for f in frames], [0, 125, 625, 875])
        self.assertEqual(frames[1]["change_score"], 255)
        self.assertTrue(0 < frames[2]["change_score"] < 10)
        self.assertEqual(result["window"]["frame_count"], 4)
        self.assertEqual(result["window"]["covered_end_ms"], 875)

    def test_change_endpoint_does_not_take_an_interior_slot(self):
        def last_cut(_src, t, out, **_kwargs):
            Image.new("L", (160, 90), 255 if t == 875 else 0).save(out)

        with patch.object(pipeline, "extract_frame", side_effect=last_cut):
            result = pipeline.frames(self.cfg, VID, start_ms=0, end_ms=875,
                                     fps=8, max_frames=4, mode="change", sheet=True)
        times = [t["t_ms"] for t in result["sheet_tiles"]]
        self.assertEqual(len(set(times)), 4)
        self.assertEqual((times[0], times[-1]), (0, 875))
        self.assertTrue(any(250 < t < 875 for t in times))

    def test_change_falls_back_to_scores_on_missing_preview(self):
        missing = Path(self.tmp.name) / "missing.jpg"
        images = [{"path": missing} for _ in range(5)]
        scores, previews = pipeline._change_scores(images)
        self.assertEqual(scores, [0.0] * 5)
        self.assertFalse(previews)
        self.assertEqual(pipeline._change_indices([0, 1, 9, 2, 20], previews, 3), {0, 2, 4})
        self.assertEqual(pipeline._change_indices(scores, previews, 6), set(range(5)))

    def test_uniform_never_scores_changes(self):
        with patch.object(pipeline, "extract_frame", side_effect=fake_extract), \
                patch.object(pipeline, "_change_scores", side_effect=AssertionError):
            result = pipeline.frames(self.cfg, VID, start_ms=0, end_ms=875,
                                     fps=8, max_frames=4, mode="uniform")
        self.assertEqual(result["frame_count"], 4)

    def test_path_overview_spans_source_and_preserves_explicit_zero(self):
        with patch.object(pipeline, "extract_frame", side_effect=fake_extract):
            view = pipeline.frames(self.cfg, VID, sheet=True)
            self.assertEqual([w["at_ms"] for w in view["windows"]], list(range(3000, 60000, 6000)))
            self.assertTrue(view["sheet"])
            detail = pipeline.frames(self.cfg, VID, at_ms=0, count=1, sheet=True)
            self.assertFalse(detail.get("windows"))
            custom = pipeline.frames(self.cfg, VID, sheet=True, count=16)
            self.assertEqual(len(custom["windows"]), 16)

    def test_overview_reports_unavailable_candidates_only_for_unindexed_source(self):
        with patch.object(pipeline, "extract_frame", side_effect=fake_extract):
            with Database(self.cfg.db_path) as db:
                db.update_video(VID, duration_ms=7_200_000)
            ready = pipeline.frames(self.cfg, VID, sheet=True)
            self.assertNotIn("candidates_available", ready)
            with Database(self.cfg.db_path) as db:
                db.update_video(VID, status="source_ready")
            preview = pipeline.frames(self.cfg, VID, sheet=True)
            self.assertIs(preview.get("candidates_available"), False)
            # Both MCP and DSH support mode. Only MCP accepts sampling_mode.
            self.assertIn("use mode='survey'", preview["sampling_hint"])
            self.assertEqual(preview["windows"], ready["windows"])
            detail = pipeline.frames(self.cfg, VID, at_ms=0)
            self.assertNotIn("candidates_available", detail)

    def test_explicit_path_only_registers_source_and_checks_roots(self):
        with patch.object(cli, "analyze", return_value={"video_id": VID}) as register:
            self.assertEqual(cli.resolve_frame_source(self.cfg, str(self.media)), (VID, True))
            register.assert_called_once_with(self.cfg, str(self.media), profile="source_only")
            register.reset_mock()
            self.assertEqual(cli.resolve_frame_source(self.cfg, VID), (VID, False))
            with patch.object(self.cfg, "get", return_value=[str(self.media.parent / "allowed")]):
                with self.assertRaises(Video2AgentError) as exc:
                    cli.resolve_frame_source(self.cfg, str(self.media))
                self.assertEqual(exc.exception.code, "E_PATH_DENIED")
            for ref in (str(self.media.with_suffix(".txt")), "//server/public/a.mp4",
                        str(self.media.with_name("missing.mp4"))):
                with self.assertRaises(Video2AgentError):
                    cli.resolve_frame_source(self.cfg, ref)
            register.assert_not_called()

    def test_repeated_path_reuses_only_current_local_source(self):
        with Database(self.cfg.db_path) as db:
            stat = self.media.stat()
            db.update_video(VID, sha256="a" * 64, source_size=stat.st_size,
                            source_mtime_ns=stat.st_mtime_ns, status="source_ready")
        with patch.object(cli, "analyze", return_value={"video_id": "new"}) as register:
            self.assertEqual(cli.resolve_frame_source(self.cfg, str(self.media)), (VID, True))
            register.assert_not_called()
            self.media.write_bytes(b"replacement")
            self.assertEqual(cli.resolve_frame_source(self.cfg, str(self.media)), ("new", True))
            register.assert_called_once()

    def test_local_list_or_range_has_a_sheet_but_one_time_keeps_detail(self):
        p = str(self.media)
        self.assertTrue(cli.local_sheet_default(p, None, 0, 360000))
        self.assertTrue(cli.local_sheet_default(p, "1,2", None, None))
        self.assertFalse(cli.local_sheet_default(p, "0", None, None))
        self.assertFalse(cli.local_sheet_default(VID, None, 0, 360000))

    def test_only_sheet_intermediates_are_downscaled(self):
        for options, expected in (({"sheet": True}, 640), ({"windows": 3}, 640),
                                  ({"sheet": True, "crop": (0, 0, .5, .5)}, 0),
                                  ({"sheet": True, "width": 160}, 160), ({}, 1280)):
            with self.subTest(options=options), patch.object(pipeline, "extract_frames_batch", return_value={}) as batch, \
                    patch.object(pipeline, "extract_frame", side_effect=fake_extract):
                pipeline.frames(self.cfg, VID, start_ms=0, end_ms=1000, fps=4, **options)
                self.assertEqual(batch.call_args.kwargs["width"], expected)

    def test_moment_sheet_optimization_preserves_decoded_pixels(self):
        raw = Path(self.tmp.name) / "scene.jpg"
        pic = Image.new("RGB", (640, 360), "navy")
        pic.paste("white", (70, 30, 250, 310))
        pic.save(raw)
        tiles = [{"path": str(raw), "label": str(i), "t_ms": i * 1000} for i in range(8)]
        ordinary, _ = pipeline._montage(self.cfg, VID, tiles, detail=True, filename="regular.jpg")
        packed, _ = pipeline._montage(self.cfg, VID, tiles, detail=True, filename="moments_sheet_test.jpg")
        with Image.open(ordinary) as a, Image.open(packed) as b:
            self.assertEqual(a.size, b.size)
            self.assertEqual(a.tobytes(), b.tobytes())

    def test_crop_keeps_only_the_requested_pixels_and_preserves_previous_evidence(self):
        with patch.object(pipeline, "extract_frame", side_effect=fake_extract):
            previous = pipeline.frames(self.cfg, VID, at_ms=500)
            path = Path(previous["images"][0]["path"])
            original = path.read_bytes()
            cropped = pipeline.frames(self.cfg, VID, at_list_ms=[500, 750], crop=(0, 0, .5, .5))
            paths = {Path(im["path"]) for im in cropped["images"]}
            self.assertEqual(set(path.parent.glob("*.jpg")), paths | {path})
            self.assertEqual(path.read_bytes(), original)
            for frame in paths:
                with Image.open(frame) as im:
                    self.assertEqual(im.size, (160, 90))

    def test_private_batch_crops_are_not_retained_alongside_originals(self):
        def batch(src, ts, folder, *, prefix, **kwargs):
            files = {t: folder / f"{prefix}_{t}.jpg" for t in ts}
            for t, path in files.items():
                fake_extract(src, t, path)
            return files

        with patch.object(pipeline, "extract_frames_batch", side_effect=batch):
            data = pipeline.frames(self.cfg, VID, at_list_ms=[50, 110], crop=(0, .5, 1, .5))
        files = [Path(im["path"]) for im in data["images"]]
        self.assertEqual(set(files), set(files[0].parent.glob("*.jpg")))
        self.assertEqual(len(files), 2)

    def test_window_sheet_is_one_image_with_a_tile_per_frame(self):
        with patch.object(pipeline, "extract_frame", side_effect=fake_extract):
            data = pipeline.frames(self.cfg, VID, start_ms=1_000, end_ms=4_000,
                                   fps=2, max_frames=6, sheet=True)
        self.assertTrue(data["ok"])
        self.assertIn("at", data["review_hint"])
        self.assertTrue(Path(data["sheet"]).exists())
        self.assertEqual(data["images"], [data["sheet"]], "one image, not six")
        self.assertGreaterEqual(len(data["frames"]), 2)
        self.assertEqual(len(data["sheet_tiles"]), len(data["frames"]), "one tile per returned frame")
        # 6 frames is 3x2; a 3x2 sheet is 960x404.
        with Image.open(data["sheet"]) as sheet:
            self.assertEqual(sheet.size, (960, 404))
        self.assertTrue(all("path" not in row for row in data["frames"]), "no paths in the text payload")

    def test_sheet_without_a_window_is_not_forced(self):
        with patch.object(pipeline, "extract_frame", side_effect=fake_extract):
            data = pipeline.frames(self.cfg, VID, at_ms=1_000, count=1, sheet=True)
        self.assertNotIn("sheet", data)
        self.assertEqual(len(data["images"]), 1)

    def test_portrait_sheet_keeps_information_at_both_ends(self):
        def portrait(_src, _t, out, **_kwargs):
            frame = Image.new("RGB", (180, 320), (40, 40, 40))
            frame.paste((230, 30, 30), (0, 0, 180, 48))
            frame.paste((30, 210, 30), (0, 272, 180, 320))
            frame.save(out)

        with patch.object(pipeline, "extract_frames_batch", return_value={}), \
             patch.object(pipeline, "extract_frame", side_effect=portrait):
            data = pipeline.frames(self.cfg, VID, start_ms=1_000, end_ms=2_000, fps=2, sheet=True)
        with Image.open(data["sheet"]) as sheet:
            self.assertEqual(sheet.height, 342)
            top = sheet.getpixel((90, 20))
            bottom = sheet.getpixel((90, 300))
            self.assertGreater(top[0], 190)
            self.assertGreater(bottom[1], 170)

    def test_square_sheet_uses_square_tiles_and_keeps_all_edges(self):
        def square(_src, _t, out, **_kwargs):
            frame = Image.new("RGB", (300, 300), (40, 40, 40))
            frame.paste((230, 30, 30), (0, 0, 300, 40))
            frame.paste((30, 210, 30), (0, 260, 300, 300))
            frame.paste((30, 30, 230), (0, 40, 40, 260))
            frame.paste((220, 200, 30), (260, 40, 300, 260))
            frame.save(out)

        with patch.object(pipeline, "extract_frames_batch", return_value={}), \
             patch.object(pipeline, "extract_frame", side_effect=square):
            data = pipeline.frames(self.cfg, VID, start_ms=1_000, end_ms=2_000, fps=2, sheet=True)
        with Image.open(data["sheet"]) as sheet:
            self.assertEqual(sheet.size, (720, 262), "3 tiles of 240x240 + 22px label")
            self.assertGreater(sheet.getpixel((120, 12))[0], 190)
            self.assertGreater(sheet.getpixel((120, 228))[1], 170)
            self.assertGreater(sheet.getpixel((12, 120))[2], 190)
            self.assertGreater(sheet.getpixel((228, 120))[0], 180)

    def test_windows_cover_the_range_without_reading_it_all(self):
        with patch.object(pipeline, "extract_frame", side_effect=fake_extract):
            data = pipeline.frames(self.cfg, VID, start_ms=0, end_ms=60_000, windows=6)
        self.assertTrue(data["ok"])
        self.assertEqual(data["window_count"], 6)
        self.assertEqual(data["covered_ms"], 60_000)
        self.assertEqual(data["missing_ms"], 0)
        self.assertEqual(len(data["windows"]), 6)
        self.assertEqual(data["images"], [data["sheet"]])
        starts = [w["start_ms"] for w in data["windows"]]
        self.assertEqual(starts, [0, 10_000, 20_000, 30_000, 40_000, 50_000])
        # Midpoint sampling: one frame per window, not 60 seconds of frames.
        self.assertEqual(len(data["frames"]), 6)

    def test_windows_need_both_edges(self):
        with self.assertRaises(Video2AgentError) as ctx:
            pipeline.frames(self.cfg, VID, start_ms=0, windows=6)
        self.assertEqual(ctx.exception.code, "E_ARGS")
        self.assertTrue(ctx.exception.remedy)

    def test_two_ranges_do_not_share_a_sheet_file(self):
        # A fixed filename let a concurrent call overwrite the file another
        # caller was about to read: the image then showed a different range
        # than its own labels/timecodes.
        with patch.object(pipeline, "extract_frame", side_effect=fake_extract):
            first = pipeline.frames(self.cfg, VID, start_ms=1_000, end_ms=4_000,
                                    fps=2, max_frames=6, sheet=True)
            second = pipeline.frames(self.cfg, VID, start_ms=10_000, end_ms=14_000,
                                     fps=2, max_frames=6, sheet=True)
        self.assertNotEqual(first["sheet"], second["sheet"])
        self.assertTrue(Path(first["sheet"]).exists())
        self.assertTrue(Path(second["sheet"]).exists())


if __name__ == "__main__":
    unittest.main()
