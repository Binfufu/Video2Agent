"""Local DSH runtime deployment. Preview by default, never edits host configuration.

Use --candidate .promo/.../npm/package for a staged release, otherwise the dev
plugin is used. Apply a reviewed plan with --apply HASH. Restore with --rollback
ID and the hash printed by its preview. Run with DSH closed for either write.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "dsh-video2agent"
DEV = ROOT / "packages" / NAME
TARGET = Path.home() / ".dsh/profiles/desktop/node_modules" / NAME
PROMO = ROOT / ".promo"
FILES = ("index.js", "client.js", "campaign.js", "cordis.patch.yml", "package.json")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def direct(path):
    require(path.resolve(strict=True) == path and not path.is_symlink(), f"Unexpected link: {path}")
    return path


def read(folder):
    direct(folder)
    result = {n: direct(folder / n).read_bytes() for n in FILES}
    meta = json.loads(result["package.json"])
    require(meta["name"] == NAME and meta["main"] == "index.js", "Unexpected plugin")
    return result


def hashes(data):
    return {n: hashlib.sha256(data[n]).hexdigest() for n in FILES}


def plan(target, old, new):
    record = dict(target=str(target), before=hashes(old), after=hashes(new))
    digest = hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()
    return record, digest


def replace(path, expected, blob):
    require(direct(path).read_bytes() == expected, f"Concurrent change: {path}")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fp:
        fp.write(blob)
        fp.flush()
        os.fsync(fp.fileno())
    require(direct(path).read_bytes() == expected, f"Concurrent change: {path}")
    os.replace(fp.name, path)


def restore(folder, target, current):
    manifest = json.loads(direct(folder / "manifest.json").read_bytes())
    original = read(folder)
    require(manifest["target"] == str(target), "Wrong destination")
    require(hashes(original) == manifest["before"], "Backup damaged")
    for n, value in hashes(current).items():
        require(value in (manifest["before"][n], manifest["after"][n]), f"Edited since deployment: {n}")
    return original


def deploy(target, backups, old, new, token):
    record, expected = plan(target, old, new)
    require(token == expected and read(target) == old, "Preview expired")
    if old == new:
        return
    backups.mkdir(exist_ok=True)
    folder = direct(backups) / uuid.uuid4().hex
    folder.mkdir()
    print("Backup:", folder)
    for n in FILES:
        (folder / n).write_bytes(old[n])
    (folder / "manifest.json").write_text(json.dumps(record, indent=2), encoding="utf8")
    require(restore(folder, target, old) == old, "Backup mismatch")
    written = []
    try:
        for n in FILES:
            if old[n] != new[n]:
                replace(target / n, old[n], new[n])
                written.append(n)
        require(read(target) == new, "Disk verification failed")
    except BaseException:
        for n in reversed(written):
            replace(target / n, new[n], old[n])
        require(read(target) == old, f"Inspect partial update; backup at {folder}")
        raise
    print("Disk verified. Host reload and UI still unverified.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--candidate", type=Path)
    group.add_argument("--rollback")
    parser.add_argument("--apply")
    args = parser.parse_args()
    target = direct(TARGET)
    old = read(target)
    backups = direct(PROMO) / "dsh-backups"
    if args.rollback:
        require(re.fullmatch("[a-f0-9]{32}", args.rollback), "Invalid backup ID")
        new = restore(direct(backups) / args.rollback, target, old)
    else:
        source = DEV
        if args.candidate:
            source = args.candidate.absolute()
            require(
                source.resolve().is_relative_to(PROMO) and source.parts[-2:] == ("npm", "package"),
                "Expected staged npm/package under .promo",
            )
        new = read(source)
    print("Target:", target)
    print("Disk -> requested:", *(json.loads(d["package.json"])["version"] for d in (old, new)))
    if old == new:
        print("Already identical on disk. Host reload and UI unverified.")
        return
    print("Changes:", ", ".join(n for n in FILES if old[n] != new[n]))
    print("Plan SHA256:", plan(target, old, new)[1])
    if not args.apply:
        print("Preview only. No writes or permission changes.")
        return
    require(os.name == "nt", "Windows desktop only")
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    subprocess.run(
        [
            str(ps),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "$ErrorActionPreference='Stop'; if (Get-Process | Where-Object "
            "{ $_.ProcessName -eq 'DeepSeek Harness' }) { throw 'Close DSH first' }",
        ],
        check=True,
        timeout=15,
    )
    deploy(target, backups, old, new, args.apply)


if __name__ == "__main__":
    main()
