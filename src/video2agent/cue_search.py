"""Recover a phrase split by a subtitle boundary, without changing the index."""

from __future__ import annotations

import re
from typing import Any

from .db import Database
from .text import normalize_text, query_units, to_simplified

_CJK = re.compile(r"[\u3400-\u9fff]")
_MAX_LOOKUPS = 24
_Span = tuple[dict[str, Any], tuple[int, ...]]


def _neighbor(db: Database, hit: dict, forward: bool) -> dict | None:
    # Look up the immediate neighbour in time, not the next matching FTS row.
    # Check source and speaker afterwards so we cannot skip an intervening cue.
    direction, op = ("ASC", ">") if forward else ("DESC", "<")
    return db.one(
        "SELECT id, video_id, start_ms, end_ms, text, speaker, source, confidence "
        f"FROM segments s WHERE video_id=? AND (start_ms, id) {op} (?, ?) "
        "AND EXISTS (SELECT 1 FROM videos v WHERE v.id=s.video_id AND v.status='ready') "
        f"ORDER BY start_ms {direction}, id {direction} LIMIT 1",
        [hit["video_id"], hit["start_ms"], hit["id"]],
    )


def phrase_spans(db: Database, hits: list[dict], query: str, start_ms: int | None,
                 end_ms: int | None) -> list[_Span]:
    """Add only verbatim matches spanning two consecutive cues of one track."""
    needle = normalize_text(query).lower()
    if not hits or not 3 <= len(needle) <= 96:
        return []
    # Never concatenate pieces of a number, an abbreviation or a Latin word.
    cuts = [i for i in range(1, len(needle)) if needle[i] == " " or
            (_CJK.fullmatch(needle[i - 1]) and _CJK.fullmatch(needle[i]))]
    if not cuts:
        return []
    prefixes = tuple(needle[:i] for i in cuts)
    suffixes = tuple(needle[i:].lstrip() for i in cuts)
    seen = set()
    spans = []
    budget = _MAX_LOOKUPS
    for row in hits:
        text = row["text"].lower().strip()
        if not text.isascii():
            text = to_simplified(text)
        if needle in text:
            continue
        for forward, possible in ((True, text.endswith(prefixes)), (False, text.startswith(suffixes))):
            if not possible:
                continue
            if not budget:
                return spans
            budget -= 1
            other = _neighbor(db, row, forward)
            if not other or other["speaker"] != row["speaker"] or other["source"] != row["source"]:
                continue
            left, right = (row, other) if forward else (other, row)
            if left["id"] in seen:
                continue
            seen.add(left["id"])
            if (not 0 <= right["start_ms"] - left["end_ms"] <= 500
                    or right["end_ms"] - left["start_ms"] > 12000
                    or (start_ms is not None and left["end_ms"] < start_ms)
                    or (end_ms is not None and right["start_ms"] > end_ms)):
                continue
            first, second = left["text"].rstrip(), right["text"].lstrip()
            if not first or not second:
                continue
            joiner = "" if _CJK.fullmatch(first[-1]) and _CJK.fullmatch(second[0]) else " "
            combined = first + joiner + second
            haystack = to_simplified(combined).lower()
            if needle in haystack[:len(first)] or needle in haystack[len(first):] or needle not in haystack:
                continue
            scores = left["confidence"], right["confidence"]
            span = dict(left, end_ms=right["end_ms"], text=combined, rank=row["rank"],
                        confidence=None if None in scores else min(scores))
            spans.append((span, (left["id"], right["id"])))
    return spans


def concept_spans(db: Database, hits: list[dict], query: str) -> list[_Span]:
    """Find the shortest nearby runs covering dispersed English keywords.

    The anchors come from the filtered search. Retrieve *all* intervening cues
    before accepting a window, even those that did not match the query.
    """
    if len(hits) < 2 or not query.isascii() or len(query) > 96 or any(c.isdigit() for c in query):
        return []
    words = {w for w in query_units(query) if w.isalpha() and len(w) >= 3}
    if not 3 <= len(words) <= 8:
        return []
    ordered = sorted(hits, key=lambda r: (r["video_id"], r["start_ms"], r["id"]))
    found = []
    for row in ordered:
        present = words.intersection(query_units(row["text"]))
        if present == words:
            return []
        found.append(present)
    spans = []
    budget = _MAX_LOOKUPS
    for i, left in enumerate(ordered):
        if not found[i]:
            continue
        terms = set()
        for j in range(i + 1, min(i + 4, len(ordered))):
            right = ordered[j]
            if right["video_id"] != left["video_id"] or right["end_ms"] - left["start_ms"] > 12000:
                break
            terms.update(found[j])
            if terms == words:
                break  # The left endpoint is redundant.
            if terms | found[i] != words:
                continue
            if not budget:
                return spans
            budget -= 1
            rows = db.all(
                "SELECT id, start_ms, end_ms, text, speaker, source, confidence FROM segments s "
                "WHERE video_id=? AND start_ms BETWEEN ? AND ? "
                "AND EXISTS (SELECT 1 FROM videos v WHERE v.id=s.video_id AND v.status='ready') "
                "ORDER BY start_ms, id LIMIT 5",
                [left["video_id"], left["start_ms"], right["start_ms"]],
            )
            if not 2 <= len(rows) <= 4 or rows[0]["id"] != left["id"] or rows[-1]["id"] != right["id"]:
                break
            if any(not 0 <= b["start_ms"] - a["end_ms"] <= 500 or
                   a["source"] != b["source"] or a["speaker"] != b["speaker"]
                   for a, b in zip(rows, rows[1:])):
                break
            text = " ".join(r["text"].strip() for r in rows)
            if len(text) <= 160:
                scores = [r["confidence"] for r in rows]
                span = dict(left, end_ms=right["end_ms"], text=text, rank=min(left["rank"], right["rank"]),
                            confidence=None if None in scores else min(scores))
                spans.append((span, tuple(r["id"] for r in rows)))
            break
    return spans
