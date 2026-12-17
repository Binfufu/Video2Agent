"""Small bounded measurements for a selected recording window.

Callers supply decoded, presentation-time ordered frames and optional mono
samples sharing one time origin. No file access, embedding or persistent state.
An edge is an observation, not a click, an object identity or a causal claim.
"""

from __future__ import annotations

from collections.abc import Iterable
from itertools import chain, islice
from typing import Any

import numpy as np

MAX_MS = 8000
MAX_FRAMES = 1000
GRID = (5, 8)


def _sound(samples: np.ndarray, rate: int, offset: float) -> list[dict[str, Any]]:
    # Short non-overlapping RMS windows, with a longer spectral window for
    # distinguishing different tonal transients. Refine the peak locally.
    length = rate // 200
    count = samples.size // length
    if not count:
        return []
    data = np.asarray(samples, dtype=np.float32)
    if not np.isfinite(data).all() or np.max(np.abs(data)) > 1.01:
        raise ValueError("Audio must contain normalized, finite samples")
    bins = data[:count * length].reshape(count, length)
    energy = np.sqrt(np.mean(bins * bins, axis=1))
    floor = max(0.002, float(np.percentile(energy, 20)))
    events = []
    for i in range(count):
        # A sustained tone can occupy >80% of a short window. In that case
        # the global percentile describes the tone, not the preceding silence.
        local_floor = floor
        if i >= 6 and energy[i] >= 0.006 and np.max(energy[i - 6:i]) < 0.002:
            local_floor = 0.002
        if energy[i] < 3 * local_floor:
            continue
        baseline = float(np.median(energy[max(0, i - 10):i])) if i else floor
        if energy[i] < 3 * max(local_floor, baseline) or (i and energy[i] <= energy[i - 1]):
            continue
        hits = np.flatnonzero(np.abs(bins[i]) >= max(4 * local_floor, 4 * baseline, .1 * energy[i]))
        pos = int(hits[0]) if hits.size else 0
        ms = round(offset + 1000 * (i * length + pos) / rate, 2)
        if events and ms - events[-1]["ms"] < 45:
            continue
        wave = data[i * length:(i + 8) * length]
        spectrum = np.abs(np.fft.rfft((wave - wave.mean()) * np.hanning(len(wave))))
        peak = int(spectrum.argmax())
        weight = float(spectrum[max(0, peak - 1):peak + 2].sum() / max(1e-8, spectrum.sum()))
        events.append({"ms": ms, "hz": round(peak * rate / len(wave)) if peak and weight > 0.24 else None})
    return events


def _edges(previous: np.ndarray, current: np.ndarray, ms: float, gap: float) -> list[dict[str, Any]]:
    h, w = current.shape
    delta = current.astype(np.int16) - previous
    blocks = delta.reshape(GRID[0], h // GRID[0], GRID[1], w // GRID[1])
    magnitude = np.abs(blocks).mean(axis=(1, 3))
    signed = blocks.mean(axis=(1, 3))
    # Compare against other regions of this same frame. A full-screen
    # brightness change is reported separately instead of choosing one tile.
    noise = float(np.median(magnitude))
    if noise > 22:
        return [{"ms": ms, "gap_ms": gap, "kind": "global", "strength": round(noise, 1)}]
    active = magnitude >= max(7, noise * 4)
    rows = []
    for r, c in zip(*np.nonzero(active)):
        value = float(magnitude[r, c])
        polarity = float(signed[r, c]) / value
        kind = "rise" if polarity > .55 else "fall" if polarity < -.55 else "mixed"
        rows.append({"ms": ms, "gap_ms": gap, "kind": kind, "cell": [int(r), int(c)],
                     "strength": round(value, 1)})
    return rows


def measure_window(
    frames: Iterable[tuple[float, np.ndarray]],
    *,
    start_ms: float,
    end_ms: float,
    audio: np.ndarray | None = None,
    rate: int = 16000,
    audio_start_ms: float | None = None,
    budget: int = 24,
) -> dict[str, Any]:
    """Measure a short half-open window. Images must be uint8 luma, at most 160x100.

    This is a second pass for short regions found by a coarse scan, not a
    request to fetch a whole video. The caller controls decoding and seeking.
    """
    if not 0 < end_ms - start_ms <= MAX_MS or not 0 <= start_ms < end_ms < float("inf"):
        raise ValueError("Expected a nonnegative window of at most eight seconds")
    if not isinstance(budget, int) or not 1 <= budget <= 64:
        raise ValueError("Expected a budget of 1 to 64 items per modality")
    offset = start_ms if audio_start_ms is None else audio_start_ms
    sounds = []
    if audio is not None:
        if (not isinstance(rate, int) or not 8000 <= rate <= 48000 or audio.ndim != 1
                or not start_ms <= offset < end_ms or audio.size > (end_ms - offset) * rate / 1000 + .01):
            raise ValueError("Expected bounded mono audio inside the window")
        sounds = _sound(audio, rate, offset)
    previous = None
    prior_ms = None
    first = None
    seen = 0
    total = 0
    capped = False
    largest = 0.0
    edges: list[dict[str, Any]] = []
    for t, image in frames:
        if seen == MAX_FRAMES:
            capped = True
            break
        if not start_ms <= t < end_ms or (prior_ms is not None and t <= prior_ms):
            raise ValueError("Expected increasing presentation times inside the window")
        if (image.dtype != np.uint8 or image.ndim != 2 or not image.size or image.shape[0] > 100
                or image.shape[1] > 160 or image.shape[0] % GRID[0] or image.shape[1] % GRID[1]
                or (previous is not None and image.shape != previous.shape)):
            raise ValueError("Expected equally sized luma tiles divisible by the grid")
        if previous is not None:
            gap = round(float(t - prior_ms), 3)
            largest = max(largest, gap)
            step = _edges(previous, image, round(float(t), 3), gap)
            total += len(step)
            edges.extend(step)
            if len(edges) > 2 * budget:
                edges = sorted(edges, key=lambda e: -e["strength"])[:budget]
        else:
            first = float(t)
        previous = image.copy()
        prior_ms = float(t)
        seen += 1
    edges = sorted(edges, key=lambda e: -e["strength"])[:budget]
    edges.sort(key=lambda e: e["ms"])
    return {
        "grid": list(GRID), "edges": edges, "sounds": sounds[:budget],
        "coverage": {"frames": seen, "first_ms": first, "last_ms": prior_ms,
                     "max_gap_ms": largest, "frame_cap": capped,
                     "edges_dropped": total - len(edges), "sounds_dropped": max(0, len(sounds) - budget),
                     "audio_ms": None if audio is None else [offset, offset + 1000 * audio.size / rate],
                     "audio_bin_ms": None if audio is None else round(1000 * (rate // 200) / rate, 3)},
    }


def _moving_features(first: np.ndarray, preview: list[tuple[float, np.ndarray]],
                     center: tuple[int, int], radius: int, search: int) -> list[tuple[int, int]]:
    """Rank distinct corners near an untextured seed, discounting static detail."""
    if not preview:
        return []
    f = first.astype(np.float32)
    change = np.zeros_like(f)
    for _, frame in preview:
        np.maximum(change, np.abs(frame - f), out=change)
    if change.max() < 20:
        return []

    def box(a):
        # Integral image for 9x9 neighbourhood sums.
        s = np.pad(a, ((5, 4), (5, 4))).cumsum(1).cumsum(0)
        return s[9:, 9:] - s[9:, :-9] - s[:-9, 9:] + s[:-9, :-9]

    v, u = np.gradient(f)
    a, b, c = box(u*u), box(v*v), box(u*v)
    # Smaller structure tensor eigenvalue. A long straight edge is
    # distinctive across the edge but cannot constrain motion along it.
    score = (a + b - np.hypot(a-b, 2*c)) * .5
    y, x = np.indices(f.shape)
    distance2 = (x-center[0])**2 + (y-center[1])**2
    score *= np.clip(box(change) / (81 * 100), 0, 1)
    score /= 1 + distance2 / (2.5 * search)**2
    score[distance2 > (4*search)**2] = 0
    score[:radius] = score[-radius:] = score[:, :radius] = score[:, -radius:] = 0
    result = []
    threshold = max(2000, .8 * float(score.max()))
    for _ in range(3):
        i, j = np.unravel_index(score.argmax(), score.shape)
        if score[i, j] < threshold:
            break
        result.append((int(j), int(i)))
        score[(np.abs(x-j) <= 3*radius) & (np.abs(y-i) <= 3*radius)] = 0
    return result


def track_patch(
    frames: Iterable[tuple[float, np.ndarray]],
    *,
    center: tuple[int, int],
    radius: int = 5,
    search: int = 10,
    budget: int = 16,
) -> dict[str, Any]:
    """Track a small texture near a given point in a short luma window.

    Returns a time-aware polyline in thumbnail coordinates. Refuse ambiguous
    matches rather than bridging an occlusion or guessing between duplicates.
    The seed must fit inside the first frame. A flat seed may produce a
    separately labelled candidate. Its identity needs visual confirmation.
    """
    x, y = center
    if (not all(isinstance(v, int) for v in (radius, search, x, y, budget))
            or not 2 <= radius <= 8 or not 1 <= search <= 20 or not 2 <= budget <= 64):
        raise ValueError("Invalid tracking parameters")
    stream = iter(frames)
    initial = next(stream, None)
    if initial is None:
        return {"path": [], "frames": 0, "stop": "insufficient"}
    t, first = initial
    if not np.isfinite(t) or t < 0:
        raise ValueError("Expected increasing, nonnegative frame times")
    if first.ndim != 2 or first.dtype != np.uint8 or first.shape[0] > 100 or first.shape[1] > 160:
        raise ValueError("Expected equally sized luma thumbnails")
    h, w = first.shape
    if not radius <= x < w - radius or not radius <= y < h - radius:
        raise ValueError("Seed does not fit in thumbnail")
    anchor = first[y-radius:y+radius+1, x-radius:x+radius+1].astype(np.float32)
    if anchor.std() < 10:
        # A decoder may yield a mutable frame buffer. Keep only a short
        # preview, then replay it so the reported path starts at frame one.
        first = first.copy()
        preview = []
        for ts, pic in islice(stream, 19):
            if not np.isfinite(ts) or ts <= (preview[-1][0] if preview else t):
                raise ValueError("Expected increasing, nonnegative frame times")
            if ts - t >= MAX_MS:
                stream = chain([(ts, pic)], stream)
                break
            if pic.shape != first.shape or pic.dtype != first.dtype:
                raise ValueError("Expected equally sized luma thumbnails")
            preview.append((ts, pic.copy()))
        seeds = _moving_features(first, preview, center, radius, search)
        if not seeds:
            return {"path": [], "frames": 0, "stop": "flat"}
        if len(seeds) > 1:
            return {"path": [], "frames": 0, "stop": "ambiguous", "suggested_seeds_px": seeds}
        x, y = seeds[0]
        anchor = first[y-radius:y+radius+1, x-radius:x+radius+1].astype(np.float32)
        if anchor.std() < 10:
            return {"path": [], "frames": 0, "stop": "flat"}
        stream = chain(preview, stream)

    points = [(float(t), x, y)]
    reason = None
    ref = anchor
    contrast = float(np.ptp(anchor))
    loss_limit = min(40, max(23, contrast * .2))
    drift_limit = min(50, max(23, contrast * .25))
    for t, im in stream:
        if not np.isfinite(t) or t <= points[-1][0]:
            raise ValueError("Expected increasing, nonnegative frame times")
        if len(points) >= MAX_FRAMES or t - points[0][0] >= MAX_MS:
            reason = "limit"
            break
        if im.shape != (h, w) or im.dtype != np.uint8:
            raise ValueError("Expected equally sized luma thumbnails")
        x0, y0 = max(0, x-search-radius), max(0, y-search-radius)
        roi = im[y0:y+search+radius+1, x0:x+search+radius+1]
        windows = np.lib.stride_tricks.sliding_window_view(roi, ref.shape)
        # Compare each pixel across all possible locations contiguously.
        diff = windows.transpose(2, 3, 0, 1).copy() - ref[..., None, None]
        costs = np.abs(diff, out=diff).mean(axis=(0, 1))
        i, j = np.unravel_index(costs.argmin(), costs.shape)
        best = costs[i, j]
        match = windows[i, j]
        if best > loss_limit or np.abs(match - anchor).mean() > drift_limit:
            reason = "lost"
            break
        costs[max(0, i-2):i+3, max(0, j-2):j+3] = np.inf
        # Re-encoding the same icon on different backgrounds changes
        # edge samples. Allow a small fraction of its contrast as well.
        if costs.min() < best + max(3.0, .035 * contrast):
            reason = "ambiguous"
            break
        x, y = x0 + int(j) + radius, y0 + int(i) + radius
        # Adapt to gradual appearance changes without forgetting the seed.
        ref = .65 * ref + .25 * match + .1 * anchor
        points.append((float(t), x, y))
    if points[0][1:] != center:
        if len(points) < 3 or not any(max(abs(a-points[0][1]), abs(b-points[0][2])) >= 2
                                      for _, a, b in points):
            return {"path": [], "frames": 0, "stop": reason or "insufficient",
                    "suggested_seeds_px": [points[0][1:]]}
        return dict(_polyline(points, reason, budget), seed_px=center, relocated=True, candidate_only=True,
                    warning="Flat seed. Verify the candidate against the first frame.")
    return _polyline(points, reason, budget)


def _fit_turns(samples: np.ndarray, kept: list[int]) -> list[int]:
    """Minimize total squared position error within the existing point budget."""
    # Score all source frames, but bound the graph of possible endpoints.
    # Always include the greedy solution, even on very dense recordings.
    n = len(samples)
    grid = np.arange(n) if n <= 128 else np.union1d(kept, np.linspace(0, n - 1, 96, dtype=int))
    t, x, y = samples.T
    t = t - t[0]
    # Prefix moments give the residual for each line segment in constant time.
    moments = np.cumsum([np.ones(n), t, t*t, x, y, x*t, y*t, x*x + y*y], axis=1)
    left, right = np.triu_indices(len(grid), 1)
    i, j = grid[left], grid[right]
    dt = t[j] - t[i]
    vx, vy = (x[j] - x[i]) / dt, (y[j] - y[i]) / dt
    ax, ay = x[i] - vx*t[i], y[i] - vy*t[i]
    count, st, st2, sx, sy, sxt, syt, norm = moments[:, j] - moments[:, i]
    residual = (norm + (ax*ax + ay*ay)*count + 2*(ax*vx + ay*vy)*st + (vx*vx + vy*vy)*st2
                - 2*(ax*sx + ay*sy + vx*sxt + vy*syt))
    cost = np.full((len(grid), len(grid)), np.inf)
    cost[right, left] = np.maximum(0., residual)
    best = cost[:, 0]
    parents = []
    for _ in range(2, len(kept)):
        scores = cost + best
        parent = scores.argmin(axis=1)
        parents.append(parent)
        best = scores[np.arange(len(grid)), parent]
    path = [len(grid) - 1]
    for parent in reversed(parents):
        path.append(parent[path[-1]])
    return [0] + [int(grid[k]) for k in reversed(path)]


def _polyline(points: list[tuple[float, int, int]], reason: str | None, budget: int) -> dict[str, Any]:
    if len(points) < 2:
        return {"path": points, "frames": len(points), "stop": reason or "insufficient"}
    samples = np.asarray(points, dtype=np.float64)
    kept = [0, len(points) - 1]
    # Retain changes in speed as well as direction. A purely spatial line
    # simplifier drops the moment an element stops or changes velocity.
    while True:
        times = samples[:, 0]
        error = np.zeros_like(times)
        for column in (1, 2):
            fitted = np.interp(times, times[kept], samples[kept, column])
            error += (samples[:, column] - fitted) ** 2
        worst = int(error.argmax())
        if error[worst] <= 1.0 or len(kept) == budget:
            break
        kept.append(worst)
        kept.sort()
    # Skip simple tracks. Never trade a worse peak error for a better mean.
    if error[worst] > 9 and len(kept) > 2 and np.diff(times).min() >= 0.001:
        trial = _fit_turns(samples, kept)
        residual = np.zeros_like(times)
        for column in (1, 2):
            fitted = np.interp(times, times[trial], samples[trial, column])
            residual += (samples[:, column] - fitted) ** 2
        if residual.max() <= error[worst] and residual.sum() < error.sum():
            kept, error = trial, residual
            worst = int(error.argmax())
    return {"path": [points[i] for i in kept], "frames": len(points), "stop": reason,
            "max_error_px": round(float(np.sqrt(error[worst])), 3)}
