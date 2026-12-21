import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from video2agent import cli, media
from video2agent.mcp_server import McpServer, _compact_preview
from video2agent.util import Video2AgentError


class PreviewTests(unittest.TestCase):
    def test_returned_id_keeps_path_defaults_only_on_this_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            server = McpServer(home=tmp)
            other = McpServer(home=tmp)
            path = str(Path(tmp) / "in.mp4")
            vid = "vid_test"
            span = {"video_id": vid, "start": "24:00", "end": "48:00"}

            def resolve(cfg, ref):
                return vid, ref == path

            with patch.object(cli, "resolve_frame_source", side_effect=resolve), \
                    patch.object(cli, "frames", return_value={"ok": True, "video_id": vid}) as frames, \
                    patch("video2agent.mcp_server._attach_images", return_value=({}, [{"type": "image"}])):
                server._tool_frames({"video_id": path})
                server._tool_frames(span)
                self.assertTrue(frames.call_args.kwargs["sheet"])
                self.assertIsNotNone(frames.call_args.kwargs["preview_dir"])
                server._tool_frames({"video_id": vid, "at": "12,18"})
                self.assertTrue(frames.call_args.kwargs["sheet"])
                server._tool_frames({"video_id": vid, "at": "12"})
                self.assertFalse(frames.call_args.kwargs["sheet"])
                server._tool_frames(dict(span, sheet=False))
                self.assertFalse(frames.call_args.kwargs["sheet"])
                other._tool_frames(span)
                self.assertFalse(frames.call_args.kwargs["sheet"])
                self.assertIsNone(frames.call_args.kwargs["preview_dir"])

    def test_sparse_preview_uses_direct_seek_then_retries_conservatively(self):
        with tempfile.TemporaryDirectory() as tmp:
            commands = []

            def render(cmd, **kwargs):
                commands.append(cmd)
                for item in cmd:
                    if item.endswith(".jpg"):
                        Path(item).write_bytes(b"frame" if len(commands) > 1 else b"")
                return SimpleNamespace(ok=True)

            with patch.object(media, "_ffmpeg", return_value="ffmpeg"), patch.object(media, "run", side_effect=render):
                result = media.extract_frames_batch("clip.mp4", [3000, 8000], tmp, preview=True)
            self.assertEqual(list(result), [3000, 8000])
            self.assertEqual([[cmd[i+1] for i, a in enumerate(cmd) if a == "-ss"] for cmd in commands],
                             [["3.000", "8.000", "0.000", "0.000"], ["1.000", "6.000", "2.000", "2.000"]])

    def test_no_loss_of_extra_evidence(self):
        frame = {"t_ms": 12, "timecode": "00:00:00.012"}
        data = {"windows": [{"index": 0, "at_ms": 12}], "frames": [frame],
                "sheet_tiles": [dict(frame, tile=0, transcript_excerpt="note")]}
        _compact_preview(data)
        self.assertEqual(data["sheet_tiles"][0]["transcript_excerpt"], "note")
        self.assertNotIn("frames", data)
        for change in ({"t_ms": 13}, {"tile": 2}, {"timecode": "wrong"}):
            data = {"frames": [frame], "sheet_tiles": [{**frame, "tile": 0, **change}]}
            _compact_preview(data)
            self.assertEqual(data["frames"], [frame])
        data = {"frames": [dict(frame, crop={"x": 1})], "sheet_tiles": [dict(frame, tile=0)]}
        _compact_preview(data)
        self.assertIn("frames", data)

    def test_preview_files_are_private_and_removed_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            server = McpServer(home=tmp)
            original = Path(tmp) / "existing.jpg"
            original.write_bytes(b"untouched")
            seen = []

            def fail(*args, **kwargs):
                seen.append(kwargs["preview_dir"])
                (seen[-1] / "private.jpg").write_bytes(b"frame")
                raise Video2AgentError("E_FRAME", "failed")

            with patch.object(cli, "resolve_frame_source", return_value=("vid_test", True)), \
                    patch.object(cli, "frames", side_effect=fail), self.assertRaises(Video2AgentError):
                server._tool_frames({"video_id": str(Path(tmp) / "in.mp4")})
            self.assertEqual(len(seen), 1)
            self.assertFalse(seen[0].exists())
            self.assertEqual(original.read_bytes(), b"untouched")

    def test_survey_alias_preserves_explicit_settings_and_rejects_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            server = McpServer(home=tmp)
            args = {"video_id": "vid_test", "start": "5", "end": "9", "mode": "survey"}
            with patch.object(cli, "resolve_frame_source", return_value=("vid_test", False)), \
                    patch.object(cli, "frames", return_value={"ok": True}) as frames:
                server._tool_frames(args)
                self.assertEqual(frames.call_args.kwargs["mode"], "survey")
                self.assertEqual(frames.call_args.kwargs["start_ms"], 5000)
                self.assertIsNone(frames.call_args.kwargs["preview_dir"])
                self.assertNotIn("sampling_mode", args)
                with self.assertRaises(Video2AgentError):
                    server._tool_frames(dict(args, sampling_mode="change"))
                self.assertEqual(frames.call_count, 1)
