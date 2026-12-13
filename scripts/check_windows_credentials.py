"""Check the Windows user-scoped credential store with a disposable test key."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from check_media_runtime import quiet_process


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", default="node", help="Path to DSH's Node 22+ runtime")
    args = parser.parse_args()
    if sys.platform != "win32":
        raise SystemExit("Windows only")
    quiet_process()
    root = Path(__file__).resolve().parents[1]
    promo = root / ".promo"
    promo.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="credential-check-", dir=promo) as tmp:
        env = dict(os.environ, VIDEO2AGENT_HOME=str(Path(tmp) / "home"),
                   VIDEO2AGENT_NO_UPDATE_CHECK="1", VIDEO2AGENT_LITE_OCR_OFFLINE="1",
                   VIDEO2AGENT_PYTHON=sys.executable, TEMP=tmp, TMP=tmp, TMPDIR=tmp,
                   V2A_TEST_TEMP_ROOT=tmp, PYTHONPATH=str(root / "src"), PYTHONDONTWRITEBYTECODE="1")
        for key in ("VIDEO2AGENT_CLOUD_API_KEY", "SILICONFLOW_API_KEY", "VIDEO2AGENT_BIN"):
            env.pop(key, None)
        checks = [
            [sys.executable, "-B", "-m", "unittest",
             "tests.test_cloud.CloudTest.test_key_is_encrypted_and_status_hides_it"],
            [sys.executable, "-B", "-m", "unittest", "tests.test_cloud"],
            [shutil.which(args.node) or args.node, "tests/test_plugin_host_settings.mjs"],
        ]
        for cmd in checks:
            result = subprocess.run(cmd, cwd=root, env=env, timeout=180, capture_output=True,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:
                if b"E_CLOUD_SECRET_STORE" in result.stderr or b"WinError 2]" in result.stderr:
                    print("Windows user key protection unavailable. No plaintext fallback.", file=sys.stderr)
                print("Stopped at", cmd[-1], file=sys.stderr)
                return 1
    print("Windows test key round-trip and isolated host settings passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
