"""Creator listings share a snapshot across shell and Agent calls."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from video2agent.cli import main, unconfirmed_offer
from video2agent.config import load_config
from video2agent.creator import creator_uid, discover_creator
from video2agent.mcp_server import McpServer
from video2agent.pipeline import search_queries
from video2agent.util import Video2AgentError


def page(pn, count, *ids):
    videos = [{"bvid": f"BV{i:010d}", "mid": 123, "created": 1704124800, "title": f"投稿{i}",
               "author": "测试", "length": "02:03", "play": 45} for i in ids]
    return {"page": {"pn": pn, "ps": 2, "count": count}, "list": {"vlist": videos}}


class CreatorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = load_config(Path(tmp.name))

    def test_accept_only_uid_and_space(self):
        for value in ("123", "https://space.bilibili.com/123/?from=abc",
                      "https://space.bilibili.com/123/upload/video#top", "http://space.bilibili.com/123/video"):
            self.assertEqual(creator_uid(value), "123")
        for value in ("", "0", "-2", "123/video", "123?x", "https://space.bilibili.com.evil/123",
                      "https://space.bilibili.com@evil/123", "https://space.bilibili.com/123/../456"):
            with self.assertRaises(Video2AgentError):
                creator_uid(value)

    @patch("video2agent.creator._pages")
    def test_cli_to_mcp_paging(self, pages):
        pages.return_value = (p for p in [page(1, 3, 1, 2), page(2, 3, 3)])
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(main(["discover", "--home", str(self.cfg.home), "--creator", "123",
                                   "--limit", "1", "--json"]), 0)
        first = json.loads(buf.getvalue())
        self.assertFalse(first["complete"])
        self.assertEqual(first["collected"], 3)
        self.assertEqual(len(first["candidates"]), 1)
        item = first["candidates"][0]
        self.assertEqual(item["video_id"], "BV0000000001")
        self.assertEqual(item["duration_ms"], 123000)
        self.assertEqual(item["published_at"], "2024-01-02")
        self.assertEqual(item["stats"]["play"], 45)
        server = McpServer(home=str(self.cfg.home))
        args = {"creator": "https://space.bilibili.com/123/", "cursor": first["next_cursor"]}
        result = server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                        "params": {"name": "video_discover", "arguments": args}})["result"]
        last = json.loads(result["content"][0]["text"])
        self.assertTrue(last["complete"])
        self.assertIsNone(last["next_cursor"])
        self.assertEqual([x["title"] for x in last["candidates"]], ["投稿2", "投稿3"])
        pages.assert_called_once()
        for bad in ({"cursor": "x"}, {"creator": "123", "url": "x"}, {"creator": "123", "query": "x"}):
            with self.assertRaises(Video2AgentError):
                server._tool_discover(bad)

    def test_small_request_defers_long_tail_and_resume_keeps_order(self):
        visits = []

        def source(cfg, uid, first):
            for pn in range(first, 14):
                visits.append(pn)
                yield page(pn, 26, 2 * pn - 1, 2 * pn)

        with patch("video2agent.creator._pages", side_effect=source):
            first = discover_creator(self.cfg, "123", limit=1)
            self.assertEqual(visits, [1])
            self.assertEqual((first["total"], first["collected"]), (26, 2))
            self.assertNotIn("blocked", first)
            items = list(first["candidates"])
            current = first
            while not current["complete"]:
                current = discover_creator(self.cfg, "123", cursor=current["next_cursor"], limit=3)
                self.assertTrue(current["candidates"])
                items.extend(current["candidates"])
            self.assertEqual(visits, list(range(1, 14)))
            self.assertEqual([r["title"] for r in items], [f"投稿{i}" for i in range(1, 27)])

    def test_partial_resume_without_repeating_earlier_items(self):
        def source(cfg, uid, pn):
            if pn == 1:
                yield page(1, 3, 1, 2)
                raise RuntimeError("private URL")
            self.assertEqual(pn, 2)
            yield page(2, 3, 3)
        with patch("video2agent.creator._pages", side_effect=source) as pages:
            a = discover_creator(self.cfg, "123", limit=1)
            b = discover_creator(self.cfg, "123", cursor=a["next_cursor"])
            self.assertTrue(b["blocked"])
            self.assertFalse(b["complete"])
            self.assertNotIn("private URL", str(b))
            self.assertEqual(pages.call_count, 1)
            c = discover_creator(self.cfg, "123", cursor=b["next_cursor"])
            self.assertTrue(c["complete"])
            self.assertNotIn("blocked", c)
            self.assertEqual([r["title"] for v in [a, b, c] for r in v["candidates"]], ["投稿1", "投稿2", "投稿3"])

    @patch("video2agent.creator._pages")
    def test_full_list_does_not_drop_first_offer_after_24(self, pages):
        pages.return_value = (page(i, 26, 2*i - 1, 2*i) for i in range(1, 14))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["discover", "--home", str(self.cfg.home), "--creator", "123"]), 0)
        for index in (1, 26):
            bv = f"BV{index:010d}"
            self.assertEqual(unconfirmed_offer(self.cfg, bv), bv)

    def test_blocked_is_not_empty_and_stale_cursor_fails(self):
        def blocked(*args):
            raise Video2AgentError("E_CREATOR_ACCESS", "请检查权限")
            yield
        with patch("video2agent.creator._pages", side_effect=blocked):
            result = discover_creator(self.cfg, "123")
        self.assertTrue(result["blocked"])
        self.assertFalse(result["complete"])
        self.assertIsNone(result["total"])
        with patch("video2agent.creator._pages", return_value=(p for p in [page(1, 0)])):
            self.assertTrue(discover_creator(self.cfg, "123")["complete"])
        for cursor in ("", "bogus", result["next_cursor"]):
            with self.assertRaises(Video2AgentError):
                discover_creator(self.cfg, "123", cursor=cursor)

    def test_duplicate_changed_or_malformed_page_never_counts_as_complete(self):
        wrong = page(2, 3, 3)
        wrong["list"]["vlist"][0]["mid"] = 999
        for second in (page(2, 3, 1), page(2, 4, 3), page(1, 3, 1), wrong, {}):
            with patch("video2agent.creator._pages", return_value=(p for p in [page(1, 3, 1, 2), second])):
                result = discover_creator(self.cfg, "123")
            self.assertEqual(result["collected"], 2)
            self.assertFalse(result["complete"])
            self.assertTrue(result["blocked"])

    @patch("video2agent.pipeline.search", return_value={"empty": True})
    def test_only_distinct_terms_consume_the_eight_slots(self, search):
        terms = list("abcdefghi")
        response = search_queries(self.cfg, [" a ", "a", *terms])
        self.assertEqual(response["queries"], terms[:8])
        self.assertEqual(response["unsearched_queries"], ["i"])
        self.assertEqual(search.call_count, 8)
