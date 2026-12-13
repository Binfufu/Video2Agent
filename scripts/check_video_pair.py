"""Compare two unpacked installs on the same synthetic clip, without an LLM."""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from check_media_runtime import preflight, quiet_process
from PIL import Image


def measure(home, clip):
    from video2agent import __version__
    from video2agent.mcp_server import McpServer

    server = McpServer(home=home)
    rows = []

    def call(label, name, expect, **args):
        start = time.perf_counter()
        reply = server.handle_message({"id": len(rows) + 1, "jsonrpc": "2.0", "method": "tools/call",
                                       "params": {"name": "video_" + name, "arguments": args}})
        elapsed = round((time.perf_counter() - start) * 1000, 1)
        result = reply["result"]
        blocks = result["content"]
        text = next(b["text"] for b in blocks if b["type"] == "text")
        data = json.loads(text)
        pictures = []
        for block in blocks:
            if block["type"] == "image":
                with Image.open(io.BytesIO(base64.b64decode(block["data"]))) as img:
                    pictures.append(img.convert("RGB"))
        ok = not result.get("isError") and bool(expect(data, pictures))
        rows.append(dict(case=label, passed=ok, ms=elapsed, text_bytes=len(text.encode()), images=len(pictures)))
        if not ok:
            print(label, text[:400], file=sys.stderr)
        return data

    def spoken(data, images):
        return "marigold" in json.dumps(data).lower() and not images

    def index(data, images):
        return data.get("state") == "ready" and not images

    data = call("local-index", "ingest", index, source=str(clip), profile="fast", wait_seconds=60)
    if data.get("state") in {"queued", "running"} and data.get("job_id"):
        # Continue the existing job once. Do not submit the recording again.
        initial = rows.pop()
        data = call("local-index", "ingest", index, job_id=data["job_id"], wait_seconds=45)
        rows[-1]["ms"] += initial["ms"]
        rows[-1]["text_bytes"] += initial["text_bytes"]
        rows[-1]["polls"] = 1
    if not rows[-1]["passed"]:
        raise RuntimeError("Index not ready. Stopped before running dependent checks.")
    vid = data["video_id"]
    ref = dict(video_id=vid)
    call("read-speech", "read", spoken, **ref)
    call("read-window", "read", lambda d, p: spoken(d, p) and "harbor" not in json.dumps(d),
         **ref, start="0", end="1")
    call("search-index", "search", spoken, **ref, query="marigold")
    call("cross-library", "search", lambda d, p: spoken(d, p) and vid in json.dumps(d), query="marigold")
    call("metadata", "digest", lambda d, p: d.get("duration_ms") == 4000 and not p, **ref, mode="overview")
    call("compact-digest", "digest", spoken, **ref, include_image=False)
    call("contact-sheet", "digest", lambda d, p: len(p) == 1 and p[0].width > 100, **ref)
    call("blue-source-frame", "frames", lambda d, p: len(p) == 1 and p[0].getpixel((32, 32))[2] > 190,
         **ref, at="0.5")
    call("red-source-frame", "evidence", lambda d, p: len(p) == 1 and p[0].getpixel((32, 32))[0] > 190,
         **ref, at="3", images=1)
    call("multi-frame", "frames", lambda d, p: len(p) == 1, **ref, at="0.5,3", sheet=True)
    call("reuse-index", "ingest", lambda d, p: index(d, p) and d.get("video_id") == vid,
         source=str(clip), profile="fast", wait_seconds=60)
    report = {"version": __version__, "rows": rows}
    with (home.parent / (home.name + ".json")).open("x", encoding="utf8") as out:
        json.dump(report, out, indent=2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--ocr-dir", type=Path, help="Seed both isolated homes with verified PP-OCRv4 files")
    args = parser.parse_args()
    quiet_process()
    preflight()
    root = Path(__file__).resolve().parents[1]
    promo = root / ".promo"
    promo.mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="pair-", dir=promo))
    print(run, flush=True)
    clip = run / "recording.mp4"
    subprocess.run([os.environ["FFMPEG_BIN"], "-v", "error", "-f", "lavfi", "-i",
                    "color=blue:s=320x180:r=12:d=2", "-f", "lavfi", "-i", "color=red:s=320x180:r=12:d=2",
                    "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "mpeg4", str(clip)],
                   check=True, timeout=25, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    clip.with_suffix(".srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,700\nmarigold track\n\n"
        "2\n00:00:02,000 --> 00:00:03,950\nharbor track\n", encoding="utf8")
    passed = True
    for name, install, version in [("baseline", args.baseline, "0.6.0"), ("candidate", args.candidate, "0.7.0")]:
        if not (install / "video2agent" / "__init__.py").is_file():
            raise ValueError("Expected an unpacked Python package directory")
        home = run / name
        home.mkdir()
        if args.ocr_dir:
            target = home / "models" / "ocr" / "ppocr-v4-lite"
            target.mkdir(parents=True)
            for kind, expected in (
                ("det", "d2a7720d45a54257208b1e13e36a8479894cb74155a5efe29462512d42f49da9"),
                ("rec", "48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b"),
            ):
                filename = f"ch_PP-OCRv4_{kind}_mobile.onnx"
                blob = (args.ocr_dir / filename).read_bytes()
                if hashlib.sha256(blob).hexdigest() != expected:
                    raise ValueError(f"OCR checksum mismatch for {filename}")
                (target / filename).write_bytes(blob)
        env = dict(os.environ, PYTHONPATH=str(install.resolve()), VIDEO2AGENT_HOME=str(home),
                   VIDEO2AGENT_NO_UPDATE_CHECK="1", PYTHONDONTWRITEBYTECODE="1",
                   TMP=str(home), TEMP=str(home), TMPDIR=str(home))
        for key in ("VIDEO2AGENT_CLOUD_API_KEY", "SILICONFLOW_API_KEY"):
            env.pop(key, None)
        subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--fixture", str(home)],
                       env=env, cwd=run, timeout=130, check=True)
        report = json.loads((run / (name + ".json")).read_text(encoding="utf8"))
        if report["version"] != version:
            raise ValueError("Unexpected version " + report["version"])
        failures = [r["case"] for r in report["rows"] if not r["passed"]]
        print(version, "cases", len(report["rows"]), "failed", failures, flush=True)
        passed &= not failures
    return 0 if passed else 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--fixture":
        target = Path(sys.argv[2]).resolve()
        if target.parent.parent != (Path(__file__).resolve().parents[1] / ".promo") or not target.parent.name.startswith("pair-"):
            raise ValueError("Expected isolated test home")
        measure(target, target.parent / "recording.mp4")
    else:
        sys.exit(main())
