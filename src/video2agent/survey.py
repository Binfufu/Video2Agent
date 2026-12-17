"""Bounded scan for brief events, retaining only the final contact sheet."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np
from PIL import Image

from .media import _ffmpeg
from .util import Video2AgentError, run, stable_id

COARSE_MS = 180_000


def index_path(folder: Path, video: dict, start: int, end: int) -> Path | None:
    """Only a local file with an indexed identity can reuse a scan."""
    source = str(video.get("source_path") or "")
    if not video.get("sha256") or not source or source.startswith("http"):
        return None
    try:
        stat = Path(source).stat()
    except OSError:
        return None
    # Bump the version for changes to sampling, selection or layout.
    version = "survey_detail_v1" if end - start >= COARSE_MS else "survey_v2"
    key = stable_id(version, video["sha256"], stat.st_size, stat.st_mtime_ns, start, end, length=32)
    return folder / (key + ".json")


def _checksum(index: Path, times: list[int], path: Path) -> str:
    h = hashlib.sha256(str((index.name, times)).encode())
    h.update(path.read_bytes())
    return h.hexdigest()


def cached(index: Path | None, sha: str, start: int, end: int) -> tuple[str, list[int]] | None:
    if index is None:
        return None
    try:
        # The time grid and tile format are unchanged. Reuse a verified v1
        # sheet on upgrade instead of decoding and storing a second copy.
        if index.name.startswith("survey_v2_") and not index.exists():
            index = index.with_name("survey_v1_" + index.name.removeprefix("survey_v2_"))
        if index.is_symlink() or index.stat().st_size > 2048:
            return None
        times, digest = json.loads(index.read_bytes())
        if (not isinstance(times, list) or not 1 <= len(times) <= 60
                or not all(type(t) is int and start <= t < end for t in times)
                or times != sorted(set(times))):
            return None
        # Never load an arbitrary path from metadata.
        path = index.with_name(stable_id("scan", sha, times) + ".jpg")
        if path.is_symlink() or path.stat().st_size > 4_000_000 or _checksum(index, times, path) != digest:
            return None
        return str(path), times
    except (OSError, ValueError, TypeError, RecursionError):
        return None


def publish(index: Path | None, times: list[int], path: Path, tmp: Path) -> None:
    if index is None:
        return
    try:
        stage = tmp / index.name
        stage.write_text(json.dumps([times, _checksum(index, times, path)]), encoding="utf8")
        os.replace(stage, index)
    except OSError:
        # A missing index costs one more decode, never a lost answer.
        pass


def _sample(source: str, start: int, span: int, count: int, tmp: Path, home: Path) -> list[tuple[int, Path]]:
    # Select on the original display timeline. An fps filter can duplicate a
    # stale picture into the next scene and lose the actual timestamp.
    step = span / (3 * count * 1000)
    vf = (f"select='isnan(prev_selected_t)+gt(floor(t/{step:.9f}),floor(prev_selected_t/{step:.9f}))',"
          "scale=384:384:force_original_aspect_ratio=decrease:force_divisible_by=2")
    # For sparse scans decode reference pictures only. Keep every picture
    # available for fine timing and for codecs with sparse reference frames.
    sparse = step >= 0.5
    cmd = [_ffmpeg(home=home, auto_install=True), "-nostdin", "-v", "error", "-threads", "3",
           *(["-skip_frame", "noref"] if sparse else []),
           "-ss", f"{start / 1000:.3f}", "-t", f"{span / 1000:.3f}", "-i", source,
           "-map", "0:V:0", "-an", "-vf", vf, "-frames:v", str(3 * count),
           "-fps_mode", "passthrough", "-enc_time_base", "1:1000", "-frame_pts", "1",
           "-threads:v", "1", "-q:v", "3", str(tmp / "%09d.jpg")]
    result = run(cmd, timeout=65)
    points = sorted((start + int(p.stem), p) for p in tmp.glob("*.jpg") if p.stem.isdecimal())
    if not result.ok or not points:
        raise Video2AgentError("E_FRAME", "无法读取这段画面，请缩小时间范围或指定时间点。")
    return points


def _same_view(left: np.ndarray, right: np.ndarray) -> bool:
    # Similar mean colors alone can confuse a dark wide shot with a close-up.
    if np.abs(left - right).mean() > 15:
        return False
    a = left.mean(axis=2)
    b = right.mean(axis=2)
    a -= a.mean()
    b -= b.mean()
    scale = float(np.linalg.norm(a) * np.linalg.norm(b))
    return scale > 0 and float((a * b).sum()) >= 0.85 * scale


def _edge_density(mono: Image.Image) -> float:
    # Count strong edges in both directions on a subset of the decoded pixels.
    # The 96 px thumbnail used for scene changes erases small lettering.
    if min(mono.size) < 2:
        return 0.0
    pixels = np.asarray(mono, dtype=np.int16)
    horizontal = np.abs(np.diff(pixels[::4], axis=1))
    vertical = np.abs(np.diff(pixels[:, ::4], axis=0))
    return float((horizontal > 24).mean() + (vertical > 24).mean())


def select(points: list[tuple[int, Path]], start: int, end: int, count: int) -> list[tuple[int, Path]]:
    """Keep time coverage. Within each slot favor clear, visually distinct shots."""
    detail: dict[int, float] = {}
    bins: dict[int, list[tuple[int, Path, np.ndarray, float]]] = {}
    for t, path in points:
        if not start <= t < end:
            continue
        with Image.open(path) as image:
            tiny = np.asarray(image.convert("RGB").resize((16, 12)), dtype=np.float32)
            mono = image.convert("L")
            gray = np.asarray(mono.resize((96, 54)), dtype=np.float32)
            if end - start >= COARSE_MS:
                detail[t] = _edge_density(mono)
        # Penalize fades and motion blur. Limit the influence of texture so a
        # static caption cannot dominate a genuine cut.
        sharp = min(1.0, float(np.abs(np.diff(gray, axis=1)).mean()) / 8)
        quality = sharp + min(1.0, float(gray.std()) / 24)
        bins.setdefault((t - start) * count // (end - start), []).append((t, path, tiny, quality))
    # Optimize the whole sequence. A sharp frame at the end of a slot may
    # duplicate the only view in the next one, hiding a short earlier shot.
    # Keep exactly one real frame per occupied slot and the same time prior.
    choices = []
    previous = None
    totals = None
    for slot in sorted(bins):
        group = bins[slot]
        center = start + (slot + 0.5) * (end - start) / count
        scores = np.array([q - 0.6 * abs(t - center) * count / (end - start) for t, _, _, q in group])
        current = np.stack([item[2] for item in group])
        parents = None
        if previous is not None and totals is not None:
            change = np.abs(previous[:, None] - current).mean(axis=(2, 3, 4))
            transitions = totals[:, None] + np.minimum(1.0, change / 48)
            parents = transitions.argmax(axis=0)
            scores += transitions.max(axis=0)
        choices.append((group, parents))
        previous, totals = current, scores
    if totals is None:
        return []
    selected = []
    best = int(totals.argmax())
    for group, parents in reversed(choices):
        t, path, view, _ = group[best]
        if detail:
            # Only replace a nearby, similar view when substantial detail
            # appears. Keep brief inserts and the original slot boundaries.
            original = t
            threshold = 1.5 * detail[t] + 0.005
            for alt, candidate, other, _ in group:
                if (abs(alt - original) <= 1600 and detail[alt] > threshold
                        and _same_view(view, other)):
                    t, path, threshold = alt, candidate, detail[alt]
        selected.append((t, path))
        if parents is not None:
            best = int(parents[best])
    return selected[::-1]


def scan(source: str, start: int, end: int, tmp: Path, home: Path) -> list[tuple[int, Path]]:
    count = min(60, max(2, math.ceil((end - start) / 500)))
    points = _sample(source, start, end - start, count, tmp, home)
    return select(points, start, end, count)
