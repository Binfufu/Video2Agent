import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from video2agent.cli import main
from video2agent.config import load_config
from video2agent.db import Database
from video2agent.mcp_server import McpServer, _tool_definitions
from video2agent.observation import observe, open_source
from video2agent.util import Video2AgentError


class ObservationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = load_config(self.root)
        self.path = self.root / "private-source.mp4"
        self.path.write_bytes(b"original")
        info = self.path.stat()
        self.row = dict(id="vid_probe", source_kind="local", source_uri=str(self.path),
                        source_path=str(self.path), source_size=info.st_size,
                        source_mtime_ns=info.st_mtime_ns, status="ready", fps=120,
                        sha256=hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.save()

    def save(self, **changes):
        with Database(self.cfg.db_path) as db:
            db.upsert_video({**self.row, **changes})

    def test_cli_mcp_equivalent_and_no_private_paths(self):
        schema = next(t for t in _tool_definitions() if t["name"] == "video_digest")
        self.assertIn("state", schema["inputSchema"]["properties"]["mode"]["enum"])
        reply = McpServer(home=self.root)._tool_digest(dict(video_id="vid_probe", mode="state"))
        self.assertFalse(reply["isError"])
        text = reply["content"][0]["text"]
        self.assertNotIn(self.path.name, text)
        self.assertNotIn(self.row["sha256"], text)
        self.assertLess(len(text), 600)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["overview", "vid_probe", "--state", "--home", str(self.root), "--json"]), 0)
        self.assertEqual(json.loads(text), json.loads(out.getvalue()))

    def test_read_only_from_start_and_closed(self):
        snapshot = observe(self.cfg, "vid_probe")
        self.assertEqual(snapshot["fps"], 120)
        with open_source(self.cfg, "vid_probe", revision=snapshot["revision"]) as src:
            self.assertFalse(src.writable())
            self.assertEqual(src.read(), b"original")
        self.assertTrue(src.closed)

    def test_same_size_same_time_replacement_fails(self):
        rev = observe(self.cfg, "vid_probe")["revision"]
        self.path.write_bytes(b"replaced")
        os.utime(self.path, ns=(self.row["source_mtime_ns"],) * 2)
        with self.assertRaises(Video2AgentError) as error:
            with open_source(self.cfg, "vid_probe", revision=rev):
                self.fail("stale source exposed")
        self.assertEqual(error.exception.code, "E_SOURCE_CHANGED")

    def test_revision_bound_to_one_id(self):
        rev = observe(self.cfg, "vid_probe")["revision"]
        self.save(id="vid_second")
        with self.assertRaises(Video2AgentError):
            with open_source(self.cfg, "vid_second", revision=rev):
                self.fail("wrong video")

    def test_deferred_missing_and_released(self):
        for state, extra in [("missing", {}), ("released", {"media_released_at": "today"}),
                             ("deferred", {"meta_json": '{"media_state":"deferred"}'})]:
            with self.subTest(state=state):
                self.save(source_path=None, **extra)
                result = observe(self.cfg, "vid_probe")
                self.assertEqual(result["media"], state)
                with self.assertRaises(Video2AgentError):
                    with open_source(self.cfg, "vid_probe", revision=result["revision"]):
                        self.fail("missing source")

    def test_reject_unfinished_and_unknown(self):
        self.save(status="failed")
        for vid in ("vid_probe", "vid_missing"):
            with self.assertRaises(Video2AgentError):
                observe(self.cfg, vid)

    def test_no_hash_no_handoff(self):
        self.save(sha256=None)
        self.assertIsNone(observe(self.cfg, "vid_probe")["revision"])
        with self.assertRaises(Video2AgentError):
            with open_source(self.cfg, "vid_probe", revision=""):
                self.fail("unverified")
