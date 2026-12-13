"""Compact index snapshot and read-only source access for trusted local code."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO

from .config import Config
from .db import Database, media_state
from .pipeline import _stored_caption_mismatch, require_ready
from .util import Video2AgentError


def _revision(video: dict[str, Any]) -> str | None:
    if not video.get("sha256"):
        return None
    return hashlib.sha256(f"{video['id']}:{video['sha256']}".encode()).hexdigest()


def observe(cfg: Config, video_id: str) -> dict[str, Any]:
    """Counts describe stored rows, not completeness or file integrity."""
    with Database(cfg.db_path) as db:
        db.conn.execute("BEGIN")
        video = require_ready(db.get_video(video_id), video_id)
        counts = db.counts(video_id)
        mismatch = _stored_caption_mismatch(db, video)
    state = media_state(video)
    if state == "ready":
        try:
            info = Path(video["source_path"]).stat()
            if video.get("source_size") not in (None, info.st_size):
                state = "changed"
            elif video.get("source_mtime_ns") not in (None, info.st_mtime_ns):
                state = "unverified"
        except OSError:
            state = "missing"
    return {
        "ok": True, "video_id": video_id, "revision": _revision(video),
        "duration_ms": video.get("duration_ms"), "fps": video.get("fps"),
        "width": video.get("width"), "height": video.get("height"),
        "media": state, "indexed": counts,
        "transcript": "mismatch" if mismatch else "indexed" if counts["segments"] else "absent",
    }


@contextmanager
def open_source(cfg: Config, video_id: str, *, revision: str) -> Iterator[BinaryIO]:
    """Only for local callers already authorized to read this library and file.

    Revision pins content, not permission. Never serve the handle over MCP.
    """
    with Database(cfg.db_path) as db:
        video = require_ready(db.get_video(video_id), video_id)
    if not revision or revision != _revision(video):
        raise Video2AgentError("E_SOURCE_CHANGED", "Source revision unavailable or different.")
    if media_state(video) != "ready":
        raise Video2AgentError("E_MEDIA_MISSING", "Original media unavailable locally.")
    try:
        stream = Path(video["source_path"]).open("rb")
    except OSError:
        raise Video2AgentError("E_MEDIA_MISSING", "Original media unavailable locally.") from None
    with stream:
        before = os.fstat(stream.fileno())
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        after = os.fstat(stream.fileno())
        if (digest != video["sha256"] or before.st_size != after.st_size
                or before.st_mtime_ns != after.st_mtime_ns):
            raise Video2AgentError("E_SOURCE_CHANGED", "Original media changed since indexing.")
        stream.seek(0)
        yield stream
