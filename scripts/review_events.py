"""Experimental local second pass. Requires optional PyAV; never fetches media.

Run with an installed Video2Agent or PYTHONPATH=src. Supply an authorized
video_id and its observed revision. Output coordinates refer to the encoded
160 x 90 thumbnail, before display rotation. Times are in milliseconds.
"""
import argparse
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np

from video2agent.config import load_config
from video2agent.observation import open_source
from video2agent.timing import MAX_MS, measure_window, track_patch


def _frames(container, start, end, origin, roi):
    stream = container.streams.video[0]
    stream.thread_count = 1
    container.seek(int((start + origin) * 1000), backward=True)
    rows = cols = None
    size = None
    for frame in container.decode(stream):
        if frame.pts is None:
            raise ValueError("Missing presentation timestamp")
        t = round(1000 * frame.time - origin, 5)
        if t >= end:
            return
        if t < start:
            continue
        if frame.format.name not in ("yuv420p", "yuv422p", "yuv444p", "gray", "nv12"):
            frame = frame.reformat(format="gray")
        plane = frame.planes[0]
        gray = np.ndarray((frame.height, frame.width), dtype=np.uint8,
                          buffer=plane, strides=(plane.line_size, 1))
        if size != gray.shape:
            size = gray.shape
            x, y, w, h = roi
            rows = np.floor((y + np.arange(90) * h / 90) * frame.height).astype(int)
            cols = np.floor((x + np.arange(160) * w / 160) * frame.width).astype(int)
        # In small crops a one-pixel shift can erase a thin contour. Filter
        # the crop before resizing instead of sampling one pixel per block.
        if w < 1 or h < 1:
            from PIL import Image

            top, left = int(y * frame.height), int(x * frame.width)
            bottom = max(top+1, round((y+h)*frame.height))
            right = max(left+1, round((x+w)*frame.width))
            tile = Image.fromarray(gray[top:bottom, left:right])
            yield t, np.asarray(tile.resize((160, 90), Image.Resampling.BILINEAR))
        else:
            yield t, gray[rows[:, None], cols]


def _audio(container, start, end, origin):
    import av

    if not container.streams.audio:
        return None, None
    converter = av.AudioResampler(format="fltp", layout="mono", rate=16000)
    stream = container.streams.audio[0]
    container.seek(int((max(0, start - 100) + origin) * 1000), backward=True)
    samples = np.zeros((end-start)*16, dtype=np.float32)
    lo = len(samples)
    hi = 0

    def put(frame):
        nonlocal lo, hi
        if frame.pts is None:
            raise ValueError("Missing audio timestamp")
        pos = round((1000 * frame.time - origin - start) * 16)
        left, right = max(0, pos), min(len(samples), pos + frame.samples)
        if right > left:
            if hi and left > hi + 1:
                raise ValueError("Discontinuous audio timeline")
            samples[left:right] = frame.to_ndarray()[0, left-pos:right-pos]
            lo, hi = min(lo, left), max(hi, right)

    for frame in container.decode(stream):
        if frame.pts is None:
            raise ValueError("Missing audio timestamp")
        if frame.time * 1000 - origin >= end + 10:
            break
        for packet in converter.resample(frame):
            put(packet)
    for packet in converter.resample(None):
        put(packet)
    if hi <= lo:
        return None, None
    return np.clip(samples[lo:hi], -1, 1), start + lo / 16


def review(handle, start, end, center=None, roi=(0., 0., 1., 1.)):
    import av

    if not 0 <= start < end or end - start > MAX_MS:
        raise ValueError("Expected a window between one millisecond and eight seconds")
    x, y, w, h = roi
    if not (0 <= x < x+w <= 1 and 0 <= y < y+h <= 1):
        raise ValueError("Invalid normalized region")
    with av.open(handle, options={"protocol_whitelist": "pipe", "threads": "1"}) as video:
        if not video.streams.video:
            raise ValueError("Missing video track")
        origin = (video.start_time or 0) / 1000
        if center is not None:
            result = track_patch(_frames(video, start, end, origin, roi), center=center, search=16)
        else:
            wave, offset = _audio(video, start, end, origin)
            result = measure_window(_frames(video, start, end, origin, roi), start_ms=start, end_ms=end,
                                    audio=wave, audio_start_ms=offset)
        result.update(window_ms=[start, end], encoded_grid_px=[160, 90], roi=roi)
        return result


def main():
    from check_media_runtime import preflight, quiet_process

    quiet_process()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video_id")
    parser.add_argument("revision")
    parser.add_argument("start_ms", type=int)
    parser.add_argument("end_ms", type=int)
    parser.add_argument("--center", nargs=2, type=int, metavar=("X", "Y"))
    parser.add_argument("--roi", nargs=4, type=float, default=(0., 0., 1., 1.),
                        metavar=("X", "Y", "W", "H"), help="Normalized crop before sampling")
    parser.add_argument("--home", type=Path)
    args = parser.parse_args()
    if not 0 <= args.start_ms < args.end_ms <= args.start_ms + MAX_MS:
        parser.error("Window must be positive and at most 8000 ms")
    with redirect_stdout(sys.stderr):
        preflight()
    with open_source(load_config(home=args.home), args.video_id, revision=args.revision) as handle:
        print(json.dumps(review(handle, args.start_ms, args.end_ms, args.center, args.roi)))


if __name__ == "__main__":
    main()
