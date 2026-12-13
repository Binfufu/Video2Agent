"""Local synthetic smoke test. Requires PyAV and Pillow only for this test."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import av
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def run():
    parent = ROOT / ".promo"
    parent.mkdir(exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="observation-", dir=parent))
    home = base / "library"
    os.environ.update(VIDEO2AGENT_HOME=str(home), VIDEO2AGENT_NO_UPDATE_CHECK="1",
                      TMP=str(base), TEMP=str(base), PYTHONPATH=str(ROOT / "src"))
    from video2agent.config import load_config
    from video2agent.db import Database
    from video2agent.observation import observe, open_source
    from video2agent.util import sha256_file

    clip = base / "recording.mp4"
    with av.open(str(clip), "w") as out:
        track = out.add_stream("mpeg4", rate=120)
        track.width, track.height = 320, 180
        for n in range(240):
            img = Image.new("RGB", (320, 180), "black")
            if n == 137:
                draw = ImageDraw.Draw(img)
                draw.rectangle((60, 40, 260, 140), fill="white")
                draw.text((120, 80), "V2A-731", fill="black")
            frame = av.VideoFrame.from_image(img)
            frame.pts = n
            out.mux(track.encode(frame))
        out.mux(track.encode())
    cfg = load_config(home)
    vid = "vid_highfps"
    with Database(cfg.db_path) as db:
        db.upsert_video(dict(id=vid, status="ready", source_kind="local", source_uri=str(clip),
                             source_path=str(clip), sha256=sha256_file(clip), source_size=clip.stat().st_size,
                             duration_ms=2000, width=320, height=180, fps=120))
    state = observe(cfg, vid)
    messages = [
        dict(jsonrpc="2.0", id=1, method="initialize", params=dict(protocolVersion="2025-06-18",
             capabilities={}, clientInfo=dict(name="smoke", version="1"))),
        dict(jsonrpc="2.0", method="notifications/initialized"),
        dict(jsonrpc="2.0", id=2, method="tools/call", params=dict(name="video_digest",
             arguments=dict(video_id=vid, mode="state"))),
    ]
    result = subprocess.run([sys.executable, "-B", "-m", "video2agent", "mcp", "--home", str(home)],
                            input="".join(json.dumps(m) + "\n" for m in messages), text=True,
                            encoding="utf-8", capture_output=True, timeout=30, check=True)
    replies = [json.loads(line) for line in result.stdout.splitlines()]
    reply = next(item["result"] for item in replies if item.get("id") == 2)
    payload = reply["content"][0]["text"]
    if json.loads(payload) != state or clip.name in payload:
        raise RuntimeError("MCP snapshot differs or leaks a local filename")
    hits = []
    count = 0
    with open_source(cfg, vid, revision=state["revision"]) as stream, av.open(stream) as source:
        for index, frame in enumerate(source.decode(video=0)):
            count += 1
            if frame.to_image().getpixel((100, 60))[0] > 210:
                hits.append((index, round(frame.time * 1000, 3)))
    if count != 240 or hits != [(137, 1141.667)]:
        raise RuntimeError((count, hits))
    print(json.dumps(dict(frames=count, pulse=hits, state_bytes=len(payload.encode()), home=str(home))))


if __name__ == "__main__":
    run()
