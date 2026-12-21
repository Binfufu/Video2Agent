"""Run an isolated preflight before starting any media-dependent tests."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def quiet_process():
    # Process-local. Children inherit this mode unless they explicitly reset it.
    if sys.platform == "win32":
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        flags = kernel.GetErrorMode() | 0x0001 | 0x0002 | 0x8000
        kernel.SetErrorMode(flags)
        if kernel.GetErrorMode() & flags != flags:
            raise RuntimeError("Could not enable noninteractive process mode")


def preflight():
    for tool in ("ffprobe", "ffmpeg"):
        exe = shutil.which(tool)
        if not exe:
            raise RuntimeError(f"{tool} unavailable")
        os.environ[tool.upper() + "_BIN"] = exe
        result = subprocess.run([exe, "-version"], capture_output=True, stdin=subprocess.DEVNULL, timeout=12,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode or not result.stdout.startswith((tool + " version ").encode()):
            raise RuntimeError(f"{tool} unavailable (0x{result.returncode & 0xffffffff:08x})")
        print(result.stdout.splitlines()[0].decode(errors="replace"), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", action="store_true", help="Run unittest after both probes pass")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    parent = root / ".promo"
    parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent, prefix="quiet-media-") as base:
        return run_checks(root, base, args.suite)


def run_checks(root, base, suite):
    os.environ.update(VIDEO2AGENT_HOME=str(Path(base) / "library"), VIDEO2AGENT_NO_UPDATE_CHECK="1",
                      PYTHONPATH=str(root / "src"), PYTHONDONTWRITEBYTECODE="1",
                      TEMP=base, TMP=base, TMPDIR=base)
    try:
        quiet_process()
        preflight()
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
        print(f"Preflight stopped: {error}", file=sys.stderr)
        return 78  # The release gate must not launch other media consumers.
    if suite:
        # Tests intentionally replace or clear tool overrides to exercise discovery.
        for key in ("FFPROBE_BIN", "FFMPEG_BIN"):
            os.environ.pop(key, None)
        return subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"],
                              cwd=root).returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
