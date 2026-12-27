"""Bound context without swallowing the next independent hit or changing its meaning."""

import tempfile
import unittest
from pathlib import Path

from video2agent.config import load_config
from video2agent.cross_search import search_sources
from video2agent.db import Database
from video2agent.text import tokens_for_search


class PassageBoundaryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cfg = load_config(Path(folder.name))
        self.db = Database(self.cfg.db_path)
        self.addCleanup(self.db.close)

    def store(self, vid, lines):
        self.db.upsert_video(dict(id=vid, status="ready", title="Demo", source_kind="local",
                                  source_uri=vid+".mp4", duration_ms=90000))
        self.db.insert_segments(vid, [
            dict(start_ms=start, end_ms=end, text=line, source="caption", tokens=tokens_for_search(line),
                 speaker=speaker[0] if speaker else None)
            for start, end, line, *speaker in lines
        ])

    def results(self, term, **kwargs):
        return search_sources(self.cfg, [term], **kwargs)["results"]

    def test_two_independent_sentences_have_their_own_start(self):
        self.store("intro", [(0, 5000, "The exporter has an old compatibility flag"),
                             (5000, 8000, "to enable the legacy layout."),
                             (8000, 12000, "The exporter will ignore this flag."),
                             (12000, 18000, "Remove it only after upgrading.")])
        rows = sorted(self.results("exporter"), key=lambda r: r["timecode"])
        self.assertEqual([r["timecode"] for r in rows], ["00:00:00.000", "00:00:08.000"])
        self.assertNotIn("ignore", rows[0]["snippet"])
        self.assertIn("after upgrading", rows[1]["snippet"])

    def test_keep_preceding_quantities_and_unfinished_conditions(self):
        self.store("a", [(0, 3000, "已经借出800台。"), (3000, 7000, "借用设备时请出示证件。")])
        self.store("b", [(0, 2500, "只对老用户"), (2500, 6000, "借用设备可以免押金。")])
        rows = self.results("借用设备")
        self.assertEqual({r["timecode"] for r in rows}, {"00:00:00.000"})
        self.assertEqual(len(rows), 2)
        self.assertTrue(all("800" in r["snippet"] or "老用户" in r["snippet"] for r in rows))

    def test_no_preceding_other_speaker_track_or_outside_window(self):
        self.store("talk", [(0, 2500, "这句话是主持人说的", "host"),
                            (2500, 4000, "需要先登记", "guest"),
                            (4000, 6000, "换领门票", "guest"),
                            (6000, 9500, "后面的提问", "host")])
        self.assertEqual(self.results("登记")[0]["snippet"], "需要先登记 换领门票")
        self.assertEqual(self.results("门票", start_ms=4100)[0]["snippet"], "换领门票")

    def test_repeated_partial_phrase_leaves_room_for_another_detail(self):
        self.store("talk", [(0, 2000, "orange lantern"),
                            (20000, 23000, "another orange lantern"),
                            (41000, 47000, "unlock the shutter")])
        rows = self.results("orange lantern shutter", per_video=2)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["partial_match"] for r in rows))
        self.assertTrue(any("shutter" in r["snippet"] for r in rows))
        self.assertTrue(any("lantern" in r["snippet"] for r in rows))

    def test_alias_is_a_last_resort_in_scope_and_not_a_verbatim_hit(self):
        self.store("alias", [(0, 2000, "Open PowerPoint."), (2000, 4000, "选择放映模式。")])
        self.store("literal", [(0, 2000, "打开 PPT")])
        self.assertEqual([r["video_id"] for r in self.results("PPT")], ["literal"])
        rows = self.results("PPT", video_ids=["alias"])
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["alias_match"] and rows[0]["partial_match"])
        self.assertIn("PowerPoint", rows[0]["snippet"])
        self.assertEqual(self.results("PPT", video_ids=["alias"], start_ms=5000), [])
        self.assertEqual(self.results("PPT", modalities=["ocr"]), [])

    def test_precision_and_accuracy_are_distinct(self):
        self.store("distinction", [(0, 3000, "最终准确率达到百分之八十。")])
        self.assertEqual(self.results("precision"), [])
        self.assertEqual(self.results("accuracy")[0]["video_id"], "distinction")
        self.store("right", [(0, 2500, "这里主要关注查准率。")])
        self.assertEqual([r["video_id"] for r in self.results("precision")], ["right"])
