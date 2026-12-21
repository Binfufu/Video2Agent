"""Offline tests for the private yt-dlp adapters used by Video2Agent."""

import io
import unittest
from unittest.mock import Mock

from yt_dlp.networking.common import Request, Response
from yt_dlp.networking.exceptions import CertificateVerifyError, HTTPError, ProxyError, TransportError

from video2agent._yt_plugins.bili.yt_dlp_plugins.extractor.v2a import (
    BiliBiliBangumiIE,
    BiliBiliIE,
    _annotate,
)
from video2agent._yt_plugins.bili.yt_dlp_plugins.postprocessor.v2a import V2ABiliPP, _routes
from video2agent.sources import source_metadata

P = "https://xy.mcdn.bilivideo.cn:8082/img/v-30080.m4s?sig=source"
A = "https://upos-sz.bilivideo.com/stream/v-30080.m4s?a=%2F&sig=a+b"
B = "https://cn-edge.bilivideo.com/stream/v-30080.m4s?sig=b"


def media(url=P, mirrors=(B, A)):
    return {"url": url, "_v2a_mirrors": list(mirrors)}


def route(open_request, *tracks):
    downloader = Mock(urlopen=open_request, _postprocessor_hooks=[])
    pp = V2ABiliPP(downloader)
    pp.run({"requested_formats": list(tracks)} if tracks else media())
    return downloader.urlopen


class BilibiliFailoverTests(unittest.TestCase):
    def test_extractor_preserves_keys_urls_and_selected_formats(self):
        from yt_dlp import YoutubeDL

        stream = {"baseUrl": P, "backupUrl": [B, A], "id": 80, "codecs": "avc1.640033",
                  "mimeType": "video/mp4", "width": 1920, "height": 1080, "frameRate": 24}
        with YoutubeDL({"quiet": True}, auto_init=False) as downloader:
            for cls, key in [(BiliBiliIE, "BiliBili"), (BiliBiliBangumiIE, "BiliBiliBangumi")]:
                self.assertEqual(cls.ie_key(), key)
                fmt, = cls(downloader).extract_formats({"dash": {"video": [stream]}})
                self.assertEqual(fmt["url"], P)
                self.assertEqual(_routes(fmt), (P, A, B))
                self.assertNotIn("formats", source_metadata({"formats": [fmt]}))
        self.assertEqual(stream["baseUrl"], P)

    def test_match_by_url_including_special_audio_tracks(self):
        tracks = [{"id": 1, "base_url": str(i), "backup_url": [None, f"mirror{i}"]} for i in range(4)]
        play = {"dash": {"audio": tracks[:1], "video": tracks[1:2],
                         "dolby": {"audio": tracks[2:3]}, "flac": {"audio": tracks[3]}}}
        formats = [{"url": str(i)} for i in (3, 1, 0, 2, 4)]
        _annotate(formats, play)
        for fmt in formats[:-1]:
            self.assertEqual(fmt["_v2a_mirrors"], ["mirror" + fmt["url"]])
        self.assertNotIn("_v2a_mirrors", formats[-1])

    def test_only_distinct_https_hosts_on_matching_files(self):
        invalid = [None, 0, P, P + "2", A.replace("https:", "http:"),
                   A.replace("upos-sz", "user@upos-sz"), A.replace("30080", "30216"),
                   A.replace(".com", ".com.invalid"), A.replace("bilivideo.com", "example"),
                   A.replace(".com", ".com:bad"), "https://[invalid/v-30080.m4s"]
        self.assertFalse(_routes(media(mirrors=invalid)))
        self.assertFalse(_routes(media(P.replace("bilivideo.cn", "example"))))
        self.assertEqual(_routes(media(mirrors=[*invalid, B, A, B + "2"])), (P, A, B))

    def test_retries_preserve_range_and_never_change_unrelated_requests(self):
        audio = P.replace("30080", "30216")
        opener = Mock(side_effect=[TransportError(), Mock(), Mock(), Mock(), TransportError(), Mock()])
        fetch = route(opener, media(), media(audio, [A.replace("30080", "30216")]))
        req = Request(P, headers={"Range": "bytes=55-", "Host": "old", "Authorization": "a",
                                  "Cookie": "c", "Referer": "https://www.bilibili.com/"})
        with self.assertRaises(TransportError):
            fetch(req)
        self.assertEqual(opener.call_count, 1)  # No retries outside yt-dlp.
        fetch(Request(audio))
        fetch(req)
        alternate = opener.call_args.args[0]
        self.assertEqual(alternate.headers["Range"], "bytes=55-")
        self.assertIn("Referer", alternate.headers)
        for header in ("Cookie", "Authorization", "Host"):
            self.assertNotIn(header, alternate.headers)
        self.assertEqual(req.url, P)
        fetch(req)
        with self.assertRaises(TransportError):
            fetch(req)
        fetch(req)
        self.assertEqual([call.args[0].url for call in opener.call_args_list], [P, audio, A, A, A, B])

    def test_recoverable_http_errors_cycle_but_policy_errors_do_not(self):
        def error(code):
            return HTTPError(Response(io.BytesIO(), P, {}, status=code))

        for exc, next_host in [(error(503), A), (error(403), P), (error(429), P),
                               (error(416), P), (CertificateVerifyError(), P), (ProxyError(), P)]:
            with self.subTest(exc=exc):
                opener = Mock(side_effect=[exc, Mock()])
                fetch = route(opener)
                with self.assertRaises(type(exc)):
                    fetch(Request(P))
                fetch(Request(P))
                self.assertEqual(opener.call_args.args[0].url, next_host)

    def test_broken_read_uses_next_host_on_native_resume(self):
        broken = Mock()
        broken.read.side_effect = TransportError()
        opener = Mock(side_effect=[broken, TransportError(), TransportError(), Mock()])
        fetch = route(opener)
        with self.assertRaises(TransportError):
            fetch(Request(P)).read(1024)
        for _ in range(2):
            with self.assertRaises(TransportError):
                fetch(Request(P))
        fetch(Request(P))
        self.assertEqual([call.args[0].url for call in opener.call_args_list], [P, A, B, P])

    def test_read_policy_errors_and_new_items_do_not_inherit_failover(self):
        for exc in (CertificateVerifyError(), ProxyError(), TransportError()):
            with self.subTest(exc=exc):
                broken = Mock()
                broken.read.side_effect = exc
                opener = Mock(side_effect=[broken, Mock(), Mock()])
                downloader = Mock(urlopen=opener, _postprocessor_hooks=[])
                pp = V2ABiliPP(downloader)
                pp.run(media())
                with self.assertRaises(type(exc)):
                    downloader.urlopen(Request(P)).read()
                downloader.urlopen(Request(P))
                self.assertEqual(opener.call_args.args[0].url, A if type(exc) is TransportError else P)
                pp.run({"url": P})
                downloader.urlopen(Request(P))
                self.assertEqual(opener.call_args.args[0].url, P)
