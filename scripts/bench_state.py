"""Measure the MCP text payload on a pre-indexed, deferred one-hour recording."""
from __future__ import annotations

import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    parent = root / ".promo"
    parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent, prefix="state-bench-") as tmp:
        os.environ.update(VIDEO2AGENT_HOME=tmp, VIDEO2AGENT_NO_UPDATE_CHECK="1")
        from video2agent import __version__
        from video2agent.config import load_config
        from video2agent.db import Database
        from video2agent.mcp_server import McpServer

        home = Path(tmp)
        cfg = load_config(home)
        vid = "vid_bench"
        with Database(cfg.db_path) as db:
            db.upsert_video(dict(id=vid, source_kind="url", source_uri="https://example.invalid/lesson",
                                 duration_ms=3600000, fps=30, status="ready", title="Lesson",
                                 meta_json='{"media_state":"deferred"}'))
            db.insert_segments(vid, [dict(start_ms=i * 2000, end_ms=(i + 1) * 2000, source="caption",
                                          text=f"Lesson part {i}", tokens=f"lesson part {i}") for i in range(1800)])
        server = McpServer(home=home)
        blocked = []

        def guard(event, args):
            if event in {"subprocess.Popen", "socket.connect", "socket.getaddrinfo", "os.system"}:
                blocked.append(event)
                raise RuntimeError(event)

        sys.addaudithook(guard)
        modes = ["overview", "state"]
        timings = {mode: [] for mode in modes}
        sizes = {}
        for i in range(34):
            for mode in modes[::1 if i % 2 else -1]:
                start = time.perf_counter_ns()
                result = server._tool_digest(dict(video_id=vid, mode=mode))
                elapsed = (time.perf_counter_ns() - start) / 1e6
                payload = result["content"][0]["text"]
                data = json.loads(payload)
                if result.get("isError") or blocked or tmp in payload:
                    raise RuntimeError((mode, blocked))
                if mode == "state" and (data["indexed"]["segments"] != 1800 or data["media"] != "deferred"):
                    raise RuntimeError("Expected a deferred recording with 1800 segments")
                if i >= 4:
                    timings[mode].append(elapsed)
                    sizes[mode] = len(payload.encode())
        stats = {k: dict(n=len(v), median_ms=round(statistics.median(v), 2),
                         p95_ms=round(sorted(v)[28], 2), text_bytes=sizes[k]) for k, v in timings.items()}
        print(json.dumps(dict(version=__version__, blocked=blocked, metrics=stats)))


if __name__ == "__main__":
    main()
