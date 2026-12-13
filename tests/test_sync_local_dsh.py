"""Exercise DSH synchronization on disposable files without a desktop host."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import sync_local_dsh as sync


class LocalDeployTest(unittest.TestCase):
    def setUp(self):
        sync.PROMO.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=sync.PROMO)
        self.addCleanup(temp.cleanup)
        self.target = Path(temp.name) / sync.NAME
        self.target.mkdir()
        self.backups = self.target.parent / "backups"
        self.new = sync.read(sync.DEV)
        self.old = dict(self.new)
        for n in ("index.js", "client.js"):
            self.old[n] += b"\n// previous"
        for n, data in self.old.items():
            (self.target / n).write_bytes(data)
        self.token = sync.plan(self.target, self.old, self.new)[1]

    def apply(self):
        sync.deploy(self.target, self.backups, self.old, self.new, self.token)

    def test_restore_and_repeat(self):
        self.apply()
        self.assertEqual(sync.read(self.target), self.new)
        same = sync.plan(self.target, self.new, self.new)[1]
        sync.deploy(self.target, self.backups, self.new, self.new, same)
        (folder,) = self.backups.iterdir()
        restored = sync.restore(folder, self.target, self.new)
        sync.deploy(
            self.target, self.backups, self.new, restored, sync.plan(self.target, self.new, restored)[1]
        )
        self.assertEqual(sync.read(self.target), self.old)

    def test_midway_failure(self):
        original = sync.replace

        def fail_second(path, before, after):
            if path.name == "client.js":
                raise PermissionError("simulated lock")
            original(path, before, after)

        with patch.object(sync, "replace", fail_second), self.assertRaises(PermissionError):
            self.apply()
        self.assertEqual(sync.read(self.target), self.old)

    def test_stale_preview(self):
        (self.target / "index.js").write_bytes(b"edited")
        with self.assertRaisesRegex(ValueError, "expired"):
            self.apply()
        self.assertFalse(self.backups.exists())

    def test_changed_files_and_corrupt_backup(self):
        self.apply()
        (folder,) = self.backups.iterdir()
        with self.assertRaisesRegex(ValueError, "Edited"):
            sync.restore(folder, self.target, {**self.new, "client.js": b"manual"})
        (folder / "client.js").write_bytes(b"tamper")
        with self.assertRaisesRegex(ValueError, "damaged"):
            sync.restore(folder, self.target, self.new)

    def test_wrong_plugin(self):
        (self.target / "package.json").write_bytes(b'{"name":"other"}')
        with self.assertRaisesRegex(ValueError, "Unexpected plugin"):
            self.apply()
