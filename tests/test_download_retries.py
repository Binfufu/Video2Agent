import tempfile
import unittest
from pathlib import Path
from unittest import mock

from video2agent import sources
from video2agent.config import Config
from video2agent.util import Video2AgentError


class DownloadRetryBounds(unittest.TestCase):
    """A stalled Bilibili CDN node must not cost ten minutes per video."""

    def test_mirror_plugin_is_private_to_bilibili_and_optional(self):
        cfg = Config(Path(self.enterContext(tempfile.TemporaryDirectory())))
        with (
            mock.patch.object(sources, "ffmpeg_location_for_ytdlp", return_value=None),
            mock.patch.object(sources, "_common_args", return_value=[]),
            mock.patch.object(sources, "run", return_value=mock.Mock(ok=True, stdout='{"title":"a"}')) as run,
            mock.patch.dict(sources.os.environ, YTDLP_NO_PLUGINS=""),
        ):
            for host, enabled in [("www.bilibili.com", True), ("b23.tv", True),
                                  ("bilibili.com.example", False), ("www.youtube.com", False)]:
                url = f"https://{host}/video/BV1xx411c7mD"
                sources.fetch_metadata(url, cfg, lightweight=True)
                probe = run.call_args.args[0]
                self.assertEqual("--plugin-dirs" in probe, enabled)
                self.assertNotIn("--use-postprocessor", probe)
                with self.assertRaises(Video2AgentError):
                    sources.download_video(url, cfg, video_id="demo", metadata={"formats": [{}]})
                cmd = run.call_args.args[0]
                self.assertIn("--load-info-json", cmd)
                self.assertEqual("--plugin-dirs" in cmd, enabled)
                self.assertEqual("--use-postprocessor" in cmd, enabled)
            sources.os.environ["YTDLP_NO_PLUGINS"] = "1"
            sources.fetch_metadata("https://www.bilibili.com/video/BV1xx411c7mD", cfg)
            self.assertNotIn("--plugin-dirs", run.call_args.args[0])

    def test_download_fallback_ignores_partial_and_resume_files(self):
        cfg = Config(Path(self.enterContext(tempfile.TemporaryDirectory())))
        with (
            mock.patch.object(sources, "ffmpeg_location_for_ytdlp", return_value=None),
            mock.patch.object(sources, "run", return_value=mock.Mock(ok=True, stdout="")),
        ):
            for suffix in (".part", ".ytdl", ".f30080.mp4"):
                with self.subTest(suffix=suffix):
                    vid = "vid_" + suffix[1:]
                    out = cfg.media_dir / vid
                    out.mkdir(parents=True)
                    (out / ("source" + suffix if suffix.startswith(".f") else f"source.mp4{suffix}")).touch()
                    with self.assertRaises(Video2AgentError) as ctx:
                        sources.download_video("https://example.test/video", cfg, video_id=vid, metadata={})
                    self.assertEqual(ctx.exception.code, "E_DOWNLOAD")
                    (out / "source.webm").touch()
                    path, _ = sources.download_video("https://example.test/video", cfg, video_id=vid, metadata={})
                    self.assertEqual(path, out / "source.webm")

    def test_only_plugin_startup_failure_restarts_without_plugin(self):
        cfg = Config(Path(self.enterContext(tempfile.TemporaryDirectory())))
        url = "https://www.bilibili.com/video/BV1xx411c7mD"
        with (
            mock.patch.object(sources, "ffmpeg_location_for_ytdlp", return_value=None),
            mock.patch.object(sources, "_common_args", return_value=[]),
            mock.patch.dict(sources.os.environ, YTDLP_NO_PLUGINS=""),
            mock.patch.object(sources, "run") as run,
        ):
            run.side_effect = [
                mock.Mock(ok=False, stderr="yt-dlp: error: no such option: --plugin-dirs"),
                mock.Mock(ok=True, stdout='{"id":"abc"}'),
            ]
            self.assertEqual(sources.fetch_metadata(url, cfg)["id"], "abc")
            self.assertIn("--plugin-dirs", run.call_args_list[0].args[0])
            self.assertNotIn("--plugin-dirs", run.call_args.args[0])
            run.reset_mock()
            run.side_effect = [
                mock.Mock(ok=False, stderr="KeyError: 'V2ABiliPP'"),
                mock.Mock(ok=False, stderr="ERROR: unable to download video data: HTTP Error 429: Too Many Requests"),
            ]
            with self.assertRaises(Video2AgentError) as error:
                sources.download_video(url, cfg, metadata={}, video_id="test")
            self.assertEqual(error.exception.code, "E_DOWNLOAD")
            self.assertEqual(run.call_count, 2)
            self.assertNotIn("--use-postprocessor", run.call_args.args[0])

    def test_failed_subtitles_do_not_return_a_stale_video_only_track(self):
        cfg = Config(Path(self.enterContext(tempfile.TemporaryDirectory())))
        out = cfg.media_dir / "demo"
        out.mkdir(parents=True)
        (out / "source.f30080.mp4").touch()
        with (
            mock.patch.object(sources, "ffmpeg_location_for_ytdlp", return_value=None),
            mock.patch.object(sources, "_common_args", return_value=[]),
            mock.patch.object(sources, "run", side_effect=[
                mock.Mock(ok=False, stderr="Unable to download video subtitles"),
                mock.Mock(ok=False, stderr="Audio download failed"),
            ]) as run,
        ):
            with self.assertRaises(Video2AgentError):
                sources.download_video("https://www.bilibili.com/video/BV1xx411c7mD", cfg,
                                       video_id="demo", metadata={})
            self.assertEqual(run.call_count, 2)

    def test_retries_and_socket_timeout_are_bounded(self):
        cfg = Config(Path(self.enterContext(tempfile.TemporaryDirectory(prefix="vp-dl-"))))
        captured = {}

        class Result:
            ok = False
            stdout = ""
            stderr = "[download] Got error: SSL EOF"

        def fake_run(cmd, timeout=None):
            captured["cmd"] = list(cmd)
            captured["timeout"] = timeout
            return Result()

        with mock.patch.object(sources, "fetch_metadata", return_value={}), \
             mock.patch.object(sources, "ffmpeg_location_for_ytdlp", return_value=None), \
             mock.patch.object(sources, "run", side_effect=fake_run):
            with self.assertRaises(Video2AgentError):
                sources.download_video(
                    "https://www.bilibili.com/video/BV1xx411c7mD",
                    cfg,
                    video_id="vid_dl",
                )

        cmd = captured["cmd"]
        for flag, value in (("--retries", "3"), ("--fragment-retries", "3")):
            self.assertIn(flag, cmd, flag)
            self.assertEqual(cmd[cmd.index(flag) + 1], value, flag)
        # No --retry-sleep: a malformed expression makes every download fail
        # (measured: 'linear:1:1' is rejected by yt-dlp).
        self.assertNotIn("--retry-sleep", cmd)
        # yt-dlp already defaults to a 20s socket timeout; passing it would
        # override the user's own configuration.
        self.assertNotIn("--socket-timeout", cmd)

        # String assertions alone missed an invalid value once ('linear:1:1'
        # passed this test and broke every download). Ask the real yt-dlp to
        # parse the same flags.
        import subprocess
        import sys
        parsed = subprocess.run(
            [sys.executable, "-m", "yt_dlp", "--retries", "3", "--fragment-retries", "3",
             "--version"],
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(parsed.returncode, 0, parsed.stderr[-400:])


if __name__ == "__main__":
    unittest.main()
