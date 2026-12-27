"""Public creator listings can be filtered and reused without fetching media."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from video2agent.config import Config
from video2agent.creator import discover_creator
from video2agent.util import Video2AgentError


def _page(page: int, total: int, *numbers: int):
    rows = [
        {"bvid": f"BV{n:010d}", "mid": 123, "created": 1704124800 + 86400 * (n - 1),
         "title": f"投稿{n}" if n % 2 else f"Ａｉ  第 {n} 讲", "play": {1: "--", 2: "20", 3: 100, 4: 20}.get(n)}
        for n in numbers
    ]
    return {"page": {"pn": page, "ps": 2, "count": total}, "list": {"vlist": rows}}


class CreatorFilterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Config(Path(tmp.name))
        self.path = self.cfg.home / "creator-lists" / "123.json"
        pages = patch("video2agent.creator._pages")
        self.pages = pages.start()
        self.addCleanup(pages.stop)
        self.pages.side_effect = lambda *args: (p for p in [_page(1, 4, 1, 2), _page(2, 4, 3, 4)])

    def get(self, **options):
        return discover_creator(self.cfg, "123", **options)

    @staticmethod
    def numbers(result):
        return [int(row["video_id"][2:]) for row in result["candidates"]]

    def test_title_or_and_inclusive_bilibili_dates(self):
        # The first timestamp is midnight on Jan 2 in China, Jan 1 in UTC.
        hit = self.get(titles=["AI 第", "投稿3"], after="2024/01/03", before="2024-01-04")
        self.assertEqual(self.numbers(hit), [2, 3])
        self.assertEqual((hit["total"], hit["collected"], hit["matched"]), (4, 4, 2))
        day = self.get(saved=True, after="2024.01.02", before="2024-01-02")
        self.assertEqual(self.numbers(day), [1])
        self.assertEqual(self.numbers(self.get(saved=True, sort="recent")), [4, 3, 2, 1])
        self.assertEqual(self.numbers(self.get(saved=True, sort="views")), [3, 4, 2, 1])
        self.assertEqual(self.pages.call_count, 1)

    def test_validation_before_network_and_saved_miss(self):
        for args in (dict(titles=[]), dict(titles=[" "]), dict(titles=["x"] * 9),
                     dict(titles="x"), dict(titles=[1]), dict(saved="false"),
                     dict(sort="popular"), dict(after="yesterday"), dict(before=" "),
                     dict(after="2024-02-01", before="2024-01-31"), dict(saved=True)):
            with self.subTest(args=args), self.assertRaises(Video2AgentError):
                self.get(**args)
        self.pages.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_saved_legacy_snapshot_offline_and_scoped_paging(self):
        live = self.get(limit=1)
        state = json.loads(self.path.read_bytes())
        state.pop("collected_at", None)
        self.path.write_text(json.dumps(state), encoding="utf-8")
        initial = self.path.read_bytes()
        saved = self.get(saved=True, titles=["AI"], limit=1)
        self.assertTrue(saved["listing_complete"])
        self.assertFalse(saved["complete"])
        self.assertTrue(saved["collected_at"])
        self.assertEqual(saved["collected_at_source"], "file_modified")
        self.assertEqual(self.numbers(saved), [2])
        key = saved["next_cursor"]
        more = self.get(saved=True, titles=["ａｉ"], cursor=key)
        self.assertEqual(self.numbers(more), [4])
        self.assertTrue(more["complete"])
        self.assertIsNone(more["next_cursor"])
        for args in (dict(saved=True, titles=["投稿"]), dict(saved=True, titles=["AI"], sort="recent"),
                     dict(saved=True, titles=["AI"], after="2024-01-01"), dict(titles=["AI"]), {}):
            with self.subTest(args=args), self.assertRaises(Video2AgentError):
                self.get(cursor=key, **args)
        with self.assertRaises(Video2AgentError):
            self.get(cursor=live["next_cursor"], titles=["AI"])
        self.assertEqual(self.path.read_bytes(), initial)
        self.pages.assert_called_once()
        self.get()
        with self.assertRaises(Video2AgentError):
            self.get(cursor=key, saved=True, titles=["AI"])

    def test_zero_match_blocked_and_explicit_resume(self):
        def pages(cfg, uid, page):
            if page == 1:
                yield _page(1, 4, 1, 2)
                raise RuntimeError("secret-url")
            self.assertEqual(page, 2)
            yield _page(2, 4, 3, 4)

        self.pages.side_effect = pages
        first = self.get(titles=["投稿3"])
        self.assertEqual(first["matched"], 0)
        self.assertFalse(first["listing_complete"])
        self.assertTrue(first["blocked"])
        self.assertNotIn("secret-url", str(first))
        saved = self.get(titles=["投稿3"], saved=True)
        self.assertFalse(saved["complete"])
        self.assertIsNone(saved["next_cursor"])
        self.assertEqual(saved["resume_cursor"], first["next_cursor"])
        self.pages.assert_called_once()
        last = self.get(titles=["投稿3"], cursor=saved["resume_cursor"])
        self.assertTrue(last["complete"])
        self.assertEqual(self.numbers(last), [3])
        self.assertTrue(self.get(saved=True, titles=["未投稿"])["complete"])

    def test_global_rank_is_not_paged_until_listing_is_complete(self):
        def pages(cfg, uid, page):
            if page == 1:
                yield _page(1, 4, 1, 2)
                raise Video2AgentError("E_CREATOR_ACCESS", "secret-url")
            yield _page(2, 4, 3, 4)

        self.pages.side_effect = pages
        first = self.get(sort="views", limit=1)
        self.assertEqual(self.numbers(first), [])
        self.assertFalse(first["complete"])
        self.assertNotIn("secret-url", str(first))
        second = self.get(sort="views", cursor=first["next_cursor"], limit=2)
        self.assertEqual(self.numbers(second), [3, 4])
        last = self.get(sort="views", cursor=second["next_cursor"])
        self.assertEqual(self.numbers(last), [2, 1])
        self.assertTrue(last["complete"])
        self.assertEqual(self.pages.call_count, 2)

    def test_mixed_duplicate_page_does_not_advance_checkpoint(self):
        def pages(cfg, uid, page):
            if page == 1:
                yield _page(1, 6, 1, 2)
                yield _page(2, 6, 2, 3)
                return
            self.assertEqual(page, 2)
            yield _page(2, 6, 3, 4)
            yield _page(3, 6, 5, 6)

        self.pages.side_effect = pages
        first = self.get(titles=["投稿"])
        self.assertEqual(first["collected"], 2)
        self.assertTrue(first["blocked"])
        last = self.get(titles=["投稿"], cursor=first["next_cursor"])
        self.assertEqual(self.numbers(first) + self.numbers(last), [1, 3, 5])
        self.assertTrue(last["complete"])

    def test_reordered_first_page_is_not_combined_with_stale_rows(self):
        def pages(cfg, uid, page):
            if page == 1:
                yield _page(1, 4, 1, 2)
                raise RuntimeError
            yield _page(1, 4, 2, 1)
            yield _page(2, 4, 3, 4)

        self.pages.side_effect = pages
        first = self.get(titles=["AI"])
        stale = self.get(titles=["AI"], cursor=first["next_cursor"])
        self.assertTrue(stale["blocked"])
        self.assertEqual(stale["collected"], 2)
        self.assertFalse(stale["complete"])
        self.assertEqual(self.numbers(stale), [])

    def test_failed_refresh_does_not_erase_existing_snapshot(self):
        self.get()
        previous = self.path.read_bytes()
        self.pages.side_effect = RuntimeError("private-url")
        failed = self.get(sort="views")
        self.assertTrue(failed["blocked"])
        self.assertFalse(failed["complete"])
        self.assertNotIn("private-url", str(failed))
        self.assertEqual(self.path.read_bytes(), previous)
        self.assertEqual(self.get(saved=True)["collected"], 4)

    def test_relative_bounds_frozen_across_midnight(self):
        self.get()
        with patch("video2agent.creator.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2024, 1, 5)
            page = self.get(saved=True, after="1d", limit=1)
            self.assertEqual(self.numbers(page), [3])
            clock.now.return_value = datetime(2024, 1, 6)
            tail = self.get(saved=True, after="1d", cursor=page["next_cursor"])
            self.assertEqual(self.numbers(tail), [4])

    def test_invalid_snapshot_never_looks_complete(self):
        self.get()
        state = json.loads(self.path.read_bytes())
        for broken in (dict(state, total=6), dict(state, items=[*state["items"][:3], state["items"][0]]),
                       dict(state, items=[*state["items"][:3], {}])):
            self.path.write_text(json.dumps(broken), encoding="utf-8")
            with self.assertRaises(Video2AgentError):
                self.get(sort="views", saved=True)
        self.pages.assert_called_once()
