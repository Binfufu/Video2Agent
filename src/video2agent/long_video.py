"""Bounded, extractive navigation for long recordings without a visual index."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from .util import format_timecode

LONG_VIDEO_MS = 600_000
SURVEY_MAX_MS = 360_000
_MAX_LINES = 1200
_WORDS = re.compile(r"[\u3400-\u9fff]+|[^\W_]+", re.UNICODE)


def sheet_layout(count: int, width: int, height: int) -> tuple[int, int, int, int]:
    """Maximize readable pixels within the image budget, including label rows."""
    ratio = min(2.4, max(0.42, width / height))
    side = 1440 if count <= 16 else 1840
    best = None
    for cols in range(1, min(count, 12) + 1):
        rows = math.ceil(count / cols)
        w = min(side // cols, int((side // rows - 22) * ratio), 640, int(640 * ratio))
        if w <= 0:
            continue
        h = int(w / ratio)
        score = w * h * (count / (cols * rows)) ** 0.6
        if best is None or score > best[0]:
            best = score, cols, rows, w, h
    assert best is not None
    return best[1:]


def _terms(text: str) -> set[str]:
    terms = set()
    for word in _WORDS.findall(text.casefold()):
        if "\u3400" <= word[0] <= "\u9fff":
            terms.update(word[i:i + 2] for i in range(len(word) - 1))
        elif len(word) >= 3 or word.isdecimal():
            terms.add(word)
    return terms


def landmarks(segments: list[dict[str, Any]], start: int, end: int, count: int) -> list[dict[str, Any]]:
    """Pick distinctive *actual* lines per time bin. Leave silent bins empty."""
    if end <= start or count <= 0:
        return []
    bins: dict[int, list[tuple[dict[str, Any], set[str]]]] = {}
    frequency: Counter[str] = Counter()
    # Keep term sets bounded even for a dense subtitle track. Include both
    # endpoints, not just the first N lines of the selected time range.
    lines = [seg for seg in segments if start <= int(seg["start_ms"]) < end]
    if len(lines) > _MAX_LINES:
        lines = [lines[i * (len(lines) - 1) // (_MAX_LINES - 1)] for i in range(_MAX_LINES)]
    for seg in lines:
        t = int(seg["start_ms"])
        terms = _terms(str(seg.get("text") or "")[:256])
        if terms:
            bins.setdefault((t - start) * count // (end - start), []).append((seg, terms))
            frequency.update(terms)
    picked = []
    seen: set[str] = set()

    def score(item: tuple[dict[str, Any], set[str]]) -> float:
        # Saturate length: prefer informative short phrases over rambling lines.
        terms = item[1]
        weights = sorted(1 / math.sqrt(frequency[w]) for w in terms - seen)
        return sum(weights[-10:]) / math.sqrt(min(10, len(terms)))

    for slot in sorted(bins):
        seg, terms = max(bins[slot], key=score)
        if terms - seen:
            picked.append(seg)
            seen.update(terms)
    return picked


def preview_times(duration: int, segments: list[dict[str, Any]], limit: int) -> list[int]:
    """Spread candidates across time, then let visual diversity break ties."""
    count = min(24, max(2, limit * 2))
    times = [(2 * i + 1) * duration // (2 * count) for i in range(count)]
    for seg in landmarks(segments, 0, duration, count):
        start = int(seg["start_ms"])
        slot = start * count // duration
        offset = min(1000, max(0, int(seg.get("end_ms") or start) - start) // 2)
        times[slot] = min(start + offset, (slot + 1) * duration // count - 1, duration - 250)
    return times


def timeline(segments: list[dict[str, Any]], start: int, end: int, budget: int) -> list[str]:
    """Additional navigation samples, separate from the contiguous transcript page."""
    lines = []
    for seg in landmarks(segments, start, end, min(24, budget // 96)):
        text = " ".join(str(seg["text"]).split())
        t = format_timecode(seg["start_ms"], millis=False)
        line = f"{t} {text[:86] + '…' if len(text) > 86 else text}"
        if len(line) > budget:
            break
        lines.append(line)
        budget -= len(line)
    return lines


def transcript_gaps(segments: list[dict[str, Any]], duration: int, limit: int) -> list[list[int]]:
    """Untranscribed regions can contain action, music or unrecognized speech."""
    gaps = []
    cursor = 0
    for seg in segments:
        start = min(duration, int(seg["start_ms"]))
        if start - cursor >= 2000:
            gaps.append([cursor, start])
        cursor = max(cursor, int(seg["end_ms"]))
    if duration - cursor >= 2000:
        gaps.append([cursor, duration])
    return sorted(sorted(gaps, key=lambda span: span[0] - span[1])[:limit])
