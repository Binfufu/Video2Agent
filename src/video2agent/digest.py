"""One-call, extractive video index for an agent.

This is intentionally not a generated summary. It bundles the timestamps and a
contact sheet so the host model can decide what to inspect next.
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .db import Database, media_state
from .long_video import LONG_VIDEO_MS, SURVEY_MAX_MS, preview_times, timeline, transcript_gaps
from .media import audio_profile, vad_capability
from .text import normalize_text
from .util import Video2AgentError, ensure_dir, not_ready_error, stable_id
from .visual import format_inspect_at, pick_diverse_frames, visual_frame_highlights

OCR_RELIABLE_MIN = 0.5
# Bounded on purpose: these hints ride in every digest call, so 16 cuts and 6
# silence intervals are the whole budget (roughly 120 tokens, digits only).
MAX_SCENE_CUTS = 16
MAX_SILENCES = 6
MAX_SCORE_CUES = 8
# "9-7", "2:1", "10 - 8": a score between short numbers. A date ("2024-01-01",
# "24-01-01") and a chain ("1-9-7") must not count as one; `_looks_like_score`
# applies the context checks the regex alone cannot express.
_SCORE_RE = re.compile(r"(?<![A-Za-z\d])(\d{1,2})\s*([-:：])\s*(\d{1,2})(?!\d)")
_YEAR_PREFIX = re.compile(r"\d{4}\s*[-:：]\s*$")
_DATE_PREFIX = re.compile(r"\d{4}\s*[-:：]\s*\d{1,2}\s*[-:：]\s*$")
_CHAIN_SUFFIX = re.compile(r"\s*[-:：]\s*\d")
_LABEL_PREFIX = re.compile(r"[A-Za-z]+\s*\d{1,2}\s*[:：]\s*")


def _looks_like_score(text: str) -> bool:
    # "Game 1: 9-7" consumes "1: 9" first; retrying without the label lets the
    # actual score be seen instead of being swallowed by the match before it.
    for candidate in (text, _LABEL_PREFIX.sub(" ", text)):
        for match in _SCORE_RE.finditer(candidate):
            prefix = candidate[:match.start()]
            suffix = candidate[match.end():]
            if _YEAR_PREFIX.search(prefix) or _DATE_PREFIX.search(prefix):
                continue
            if _CHAIN_SUFFIX.match(suffix):
                continue
            return True
    return False


def _score_cues(ocr: list[dict[str, Any]], max_cues: int = MAX_SCORE_CUES) -> list[dict[str, Any]]:
    """Timestamped score-like OCR lines (sports counting is otherwise blind).

    Only returned when something matches; a cue is text the model can read, not
    a computed score. Consecutive identical lines collapse to the first one.
    """
    cues: list[dict[str, Any]] = []
    previous = None
    for track in ocr:
        text = normalize_text(str(track.get("text") or ""))
        if not text or not _looks_like_score(text):
            continue
        if text == previous:
            continue
        previous = text
        cues.append({"start_ms": int(track.get("start_ms") or 0),
                     "timecode": _format_ms(int(track.get("start_ms") or 0)),
                     "text": text[:80]})
        if len(cues) >= max_cues:
            break
    return cues


def _reliable(value: Any) -> bool | None:
    if value is None:
        return None
    try:
        return float(value) >= OCR_RELIABLE_MIN
    except (TypeError, ValueError):
        return None


def _format_ms(ms: int) -> str:
    total = max(0, int(ms))
    h, rest = divmod(total, 3_600_000)
    m, rest = divmod(rest, 60_000)
    s = rest // 1000
    return f"{h:02d}:{m:02d}:{s:02d}"


def _evenly(items: list[dict[str, Any]], count: int) -> list[dict[str, Any]]:
    if count <= 0 or not items:
        return []
    if len(items) <= count:
        return items
    if count == 1:
        return [items[0]]
    idx = [round(i * (len(items) - 1) / (count - 1)) for i in range(count)]
    return [items[i] for i in idx]


def _cached_audio_profile(source_path: str, cache_dir: Path, *, max_gaps: int = MAX_SILENCES,
                          home: Path | None = None) -> dict[str, Any] | None:
    """Reuse measurements for the same source file and available VAD backend."""
    if not source_path or not Path(source_path).exists():
        return None
    try:
        st = Path(source_path).stat()
        stamp: dict[str, Any] | None = {
            "size": st.st_size, "mtime_ns": st.st_mtime_ns, "max_gaps": max_gaps, "vad": vad_capability(),
        }
    except OSError:
        stamp = None
    cache_file = Path(cache_dir) / "audio_profile.json"
    if stamp and cache_file.is_file():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and cached.get("stamp") == stamp and isinstance(cached.get("profile"), dict):
                return cached["profile"]
        except (OSError, ValueError):
            pass
    profile = audio_profile(source_path, max_gaps=max_gaps, home=home)
    if stamp and isinstance(profile, dict):
        try:
            ensure_dir(Path(cache_dir))
            cache_file.write_text(json.dumps({"stamp": stamp, "profile": profile}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return profile


def _contact_sheet(frames: list[dict[str, Any]], out_dir: Path, max_frames: int = 6,
                   *, revision: str | None = None) -> tuple[str | None, list[dict[str, Any]], int]:
    limit = max(1, min(16, int(max_frames or 6)))
    existing = [f for f in frames if f.get("path") and Path(str(f["path"])).exists()]
    picked = pick_diverse_frames(existing, limit)
    if not picked:
        return None, [], 0
    label_h = 24
    # Decode first, then size the canvas from usable tiles. This avoids both
    # a blank slot for a corrupt frame and a needlessly wide black canvas.
    raw_tiles: list[tuple[Any, dict[str, Any]]] = []
    for frame in picked:
        try:
            with Image.open(str(frame["path"])) as img:
                raw_tiles.append((img.convert("RGB"), frame))
        except Exception:
            # A corrupt frame must not become a black tile in a successful sheet.
            continue
    if not raw_tiles:
        return None, [], 0
    width, height = raw_tiles[0][0].size
    if height > width:
        tw, th = 180, 320
    elif width < 1.5 * height:
        tw, th = 240, 240
    else:
        tw, th = 320, 180
    columns = min(3, len(raw_tiles)) if len(raw_tiles) <= 9 else 4
    rows = max(1, (len(raw_tiles) + columns - 1) // columns)
    sheet = Image.new("RGB", (tw * columns, (th + label_h) * rows), (20, 20, 20))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.load_default(size=15)
    except TypeError:
        font = ImageFont.load_default()
    keys: list[dict[str, Any]] = []
    for slot, (tile, frame) in enumerate(raw_tiles):
        x = (slot % columns) * tw
        y = (slot // columns) * (th + label_h)
        fitted = ImageOps.contain(tile, (tw, th), Image.Resampling.LANCZOS)
        sheet.paste(fitted, (x + (tw - fitted.width) // 2, y + (th - fitted.height) // 2))
        draw.rectangle((x, y + th, x + tw - 1, y + th + label_h - 1), fill=(16, 16, 16))
        draw.text((x + 6, y + th + 5), _format_ms(int(frame.get("pts_ms") or 0)), fill=(235, 235, 235), font=font)
        keys.append({"index": slot, "t_ms": int(frame.get("pts_ms") or 0),
                     "timecode": _format_ms(int(frame.get("pts_ms") or 0))})
    out_dir = ensure_dir(out_dir)
    target = out_dir / (stable_id("digest_sheet", revision, [k["t_ms"] for k in keys]) + ".jpg")
    sheet.save(target, "JPEG", quality=85)
    return str(target), keys, len(keys)


def _preview(cfg: Any, video: dict[str, Any], segments: list[dict[str, Any]], out_dir: Path,
             max_frames: int) -> tuple[str | None, list[dict[str, Any]], int]:
    """One bounded sheet; do not publish preview candidates as indexed shots."""
    from .media import extract_frame, extract_frames_batch
    from .pipeline import _require_media

    _require_media(video)
    source = video["source_path"]
    times = preview_times(int(video["duration_ms"]), segments, max_frames)
    with tempfile.TemporaryDirectory(dir=ensure_dir(out_dir), prefix="preview-") as tmp:
        batch = extract_frames_batch(source, times, tmp, width=480, home=cfg.home)
        if not batch:
            for point in _evenly([{"t": t} for t in times], min(16, max_frames)):
                t = point["t"]
                path = Path(tmp) / f"{t}.jpg"
                try:
                    extract_frame(source, t, path, width=480, home=cfg.home)
                except (OSError, Video2AgentError):
                    continue
                batch[t] = path
        candidates = [{"pts_ms": t, "path": p} for t, p in sorted(batch.items())]
        return _contact_sheet(candidates, out_dir, max_frames, revision=video.get("sha256"))


def digest(cfg: Any, video_id: str, *, max_chars: int = 6000, max_frames: int = 6,
           max_ocr: int = 80, compact: bool = False, include_image: bool = True) -> dict[str, Any]:
    if include_image:
        from .pipeline import ensure_media_ready

        ensure_media_ready(cfg, video_id, need_index=True, allow_preview=compact)
    with Database(cfg.db_path) as db:
        db.conn.execute("BEGIN")
        video = db.get_video(video_id)
        if not video:
            raise Video2AgentError("E_NOT_FOUND", f"Video not found: {video_id}", "Run video2agent list.")
        if str(video.get("status") or "") != "ready":
            raise not_ready_error(video_id, video.get("status"), action="作为视频证据")
        duration = int(video.get("duration_ms") or 0)
        segments = db.get_segments(video_id, limit=10000)
        ocr = db.get_ocr_tracks(video_id, limit=1500)
        ocr_total = db.count_ocr_tracks(video_id)
        frames = db.get_frames(video_id, limit=1000)
        scenes = db.get_scenes(video_id)
    transcript: list[Any] = []
    chars = 0
    next_start = None
    # Preserve the contiguous cursor for read(). Reserve part of the compact
    # text budget only when a long transcript would otherwise be cut off.
    transcript_chars = sum(len(str(seg.get("text") or "")) for seg in segments)
    page_budget = max_chars
    if compact and duration >= LONG_VIDEO_MS and transcript_chars > max_chars and max_chars >= 800:
        page_budget -= min(2000, max_chars // 2)
    for seg in segments:
        text = str(seg.get("text") or "")
        if transcript and chars + len(text) > page_budget:
            next_start = int(seg.get("start_ms") or 0)
            break
        if compact:
            # One "HH:MM:SS text" line instead of a five-key object per segment:
            # the same content and timecode, without ~90 JSON chars of overhead.
            transcript.append(f"{_format_ms(int(seg.get('start_ms') or 0))} {text}")
        else:
            transcript.append({
                "start_ms": int(seg.get("start_ms") or 0),
                "end_ms": int(seg.get("end_ms") or 0),
                "timecode": _format_ms(int(seg.get("start_ms") or 0)),
                "text": text,
                "source": seg.get("source"),
            })
        chars += len(text)
    ocr_rows = []
    previous_text = None
    for t in ocr[:max_ocr]:
        text = normalize_text(str(t.get("text") or ""))
        # The same line read on consecutive frames is one fact; repeating it
        # bloated digest with 80 near-identical rows on a screenshot-heavy video.
        if text and text == previous_text:
            continue
        previous_text = text
        if compact:
            ocr_rows.append(f"{_format_ms(int(t.get('start_ms') or 0))} {text}")
        else:
            ocr_rows.append({
                "start_ms": int(t.get("start_ms") or 0),
                "end_ms": int(t.get("end_ms") or 0),
                "timecode": _format_ms(int(t.get("start_ms") or 0)),
                "text": t.get("text"),
                "confidence": t.get("confidence"),
                "ocr_reliable": _reliable(t.get("confidence")),
            })
    sheet, keyframes, placed = (None, [], 0)
    preview = (compact and include_image and duration >= LONG_VIDEO_MS and not frames
               and video["meta"].get("media_index_pending") and media_state(video) == "ready")
    if preview:
        sheet, keyframes, placed = _preview(cfg, video, segments, cfg.derived_dir / video_id / "frames", max_frames)
    elif include_image:
        sheet, keyframes, placed = _contact_sheet(frames, cfg.derived_dir / video_id / "frames", max_frames,
                                                 revision=video.get("sha256"))
    # Scene boundaries are already stored at ingest; exposing them costs no extra
    # work and tells the model where the picture probably changed.
    cuts = _evenly(scenes[1:], MAX_SCENE_CUTS)
    source_path = str(video.get("source_path") or "")
    audio = None
    metrics = video["meta"].get("analysis_metrics") or {}
    if (preview and segments and isinstance(metrics, dict)
            and metrics.get("transcript_source") in ("asr", "cloud_asr")):
        # No second full audio decode and VAD pass just to navigate an already
        # transcribed long video. Do not report missing lines as silence.
        audio = {"has_audio": True, "source": "transcript",
                 "untranscribed_ms": transcript_gaps(segments, duration, MAX_SILENCES)}
    elif media_state(video) != "deferred":
        audio = _cached_audio_profile(source_path, cfg.derived_dir / video_id, max_gaps=MAX_SILENCES, home=cfg.home)
    highlights = visual_frame_highlights(frames, top_k=6) if len(frames) > max(1, int(max_frames or 6)) else None
    warnings: list[dict[str, Any]] = []
    if not segments:
        warnings.append({"code": "NO_TRANSCRIPT", "message": "没有转写；digest 只含画面/OCR。"})
    if include_image and not frames and not placed:
        warnings.append({"code": "NO_FRAMES", "message": "没有采样帧；contact sheet 为空。"})
    elif include_image and placed == 0:
        warnings.append({"code": "FRAMES_UNREADABLE", "message": "有采样帧但都读不出来；contact sheet 未生成。"})
    elif include_image and placed < min(max_frames, len(frames)):
        warnings.append({"code": "CONTACT_SHEET_PARTIAL", "message": f"contact sheet 只放下 {placed} 帧；其余帧损坏或缺失。"})
    if ocr_total > max_ocr:
        warnings.append({"code": "OCR_TRUNCATED", "message": f"OCR 共 {ocr_total} 条，digest 只含前 {max_ocr} 条。"})
    if next_start is not None:
        # A digest is a sample: say where the sample ends instead of letting the
        # model treat the first N characters as the whole video.
        warnings.append({
            "code": "DIGEST_SAMPLED",
            "message": f"连续转写仅含前 {chars} 字符（到 {_format_ms(next_start)}），未覆盖全文；"
                       "若找特定内容请先按关键词检索，再按需查看画面。",
        })
    low_text = (not segments) or (transcript_chars < 150)
    transcript_source = (
        "none"
        if not segments
        else (
            (metrics.get("transcript_source") if isinstance(metrics, dict) else None)
            or segments[0].get("source")
            or "unknown"
        )
    )
    cues = _score_cues(ocr)
    payload: dict[str, Any] = {
        "ok": True,
        "video_id": video_id,
        "title": video.get("title"),
        "duration_ms": duration,
        "duration": _format_ms(duration),
        "transcript_source": transcript_source,
        "transcript": transcript,
        "transcript_format": "lines" if compact else "objects",
        "transcript_truncated": next_start is not None,
        "next_start_ms": next_start,
        **({"next": {"start": f"{next_start}ms"}} if next_start is not None else {}),
        "ocr": ocr_rows,
        "ocr_format": "lines" if compact else "objects",
        "ocr_total": ocr_total,
        "ocr_truncated": ocr_total > max_ocr,
        # Milliseconds, deliberately: 16 integers cost far fewer tokens than
        # timecode strings, and `frames --at` accepts milliseconds.
        "scene_cuts": {
            "count": max(0, len(scenes) - 1),
            "cuts_ms": [int(s.get("start_ms") or 0) for s in cuts],
            "truncated": len(scenes) - 1 > MAX_SCENE_CUTS,
        },
        # None when the media file is gone (a metadata-only record); otherwise
        # {has_audio, mean_dbfs, max_dbfs, silence_ratio, longest_silence_ms,
        #  silence_count, silences_ms[[start,end], ...]}.
        "audio": audio,
        "keyframes": keyframes,
        "contact_sheet": sheet,
        "images": [sheet] if sheet else [],
        "drilldown": {"transcript": True, "search": True, "frames": True, "crop": True},
        "warnings": warnings,
    }
    if preview:
        payload["scene_cuts"]["indexed"] = False
        payload["review_hint"] = (
            "总览为抽样，未检测全片镜头。对相似场景，按时间线对比多处候选及其前后画面，"
            "避免把其他时间的人物或动作当成答案。"
        )
    if compact and include_image and duration >= LONG_VIDEO_MS:
        payload["visual_navigation"] = {
            "survey": "For multiple missing scenes, scan the relevant intervals with frames (survey). "
                      "Use start/end in seconds. For a known time use at directly, then check adjacent frames.",
            "step_seconds": SURVEY_MAX_MS // 1000,
            "end_seconds": round(duration / 1000, 3),
        }
    if next_start is not None and page_budget != max_chars:
        samples = timeline(segments, next_start, duration, max_chars - chars)
        if samples:
            payload["later_transcript_samples"] = samples
    if cues:
        # Only present when the OCR text actually looks like a score; an empty
        # field would imply "no scoring in this video" on every non-sports video.
        payload["score_cues"] = cues
        payload["score_cues_truncated"] = len(cues) >= MAX_SCORE_CUES
    if highlights and (highlights.get("novel_moments") or highlights.get("visual_jumps")):
        inspect_at = format_inspect_at(highlights)
        vh_payload: dict[str, Any] = {
            "novel_moments_ms": [m["t_ms"] for m in highlights["novel_moments"]],
            "visual_jumps_ms": [m["t_ms"] for m in highlights["visual_jumps"][:4]],
        }
        if inspect_at:
            vh_payload["inspect_at"] = inspect_at
            if low_text:
                vh_payload["hint"] = (
                    f"无字幕视频；可用 frames(at='{inspect_at}', sheet=true) 一张拼图查看画面突变点。"
                )
            else:
                vh_payload["note"] = (
                    "仅当字幕无法回答（如短暂弹窗/无配音画面）时，再用 frames(at=inspect_at, sheet=true) 一图核查。"
                )
        payload["visual_highlights"] = vh_payload
    return payload
