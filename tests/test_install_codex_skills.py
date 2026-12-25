"""Synthetic local skills only; never touches real CODEX_HOME."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("skill_installer", Path(__file__).resolve().parents[1] / "scripts/install-codex-skills.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.source = self.root / "source"
        self.skills = self.root / "home" / "skills"
        self.backup = self.root / "backup"
        self.source.mkdir()
        self.skills.mkdir(parents=True)
        self.package(self.source, "alpha", "new")
        self.package(self.source, "beta", "new")
        self.package(self.skills, "alpha", "old")
        self.package(self.skills, "unrelated", "stay")

    def package(self, root, name, content):
        package = root / name
        package.mkdir()
        (package / "SKILL.md").write_text(f"---\nname: {name}\n---\n{installer.GENERATED_GUARD}\n{content}\n")

    def run_install(self):
        installer.install(self.source, self.skills.parent, self.backup)

    def test_replace_create_verify_backup_and_repeat(self):
        original = installer.manifest(self.skills / "alpha")
        unrelated = installer.manifest(self.skills / "unrelated")
        self.run_install()
        snapshot, = self.backup.iterdir()
        self.assertEqual(installer.manifest(snapshot / "alpha"), original)
        for name in ("alpha", "beta"):
            self.assertEqual(installer.manifest(self.skills / name), installer.manifest(self.source / name))
        self.assertEqual(installer.manifest(self.skills / "unrelated"), unrelated)
        self.run_install()
        self.assertEqual(list(self.backup.iterdir()), [snapshot])

    def test_destination_symlink_rejected_without_modification(self):
        (self.skills / "beta").symlink_to(self.skills / "unrelated", target_is_directory=True)
        with self.assertRaises(ValueError):
            self.run_install()
        self.assertIn("old", (self.skills / "alpha/SKILL.md").read_text())
        self.assertFalse(self.backup.exists())

    def test_source_symlink_rejected(self):
        (self.source / "alpha/extra").symlink_to(self.skills / "unrelated")
        with self.assertRaises(ValueError):
            self.run_install()
        self.assertFalse(self.backup.exists())

    def test_rollback_restores_existing_and_removes_new(self):
        original = installer.manifest(self.skills / "alpha")
        rename = os.rename
        def interrupted(source, dest):
            if Path(source).name == "beta":
                raise OSError("synthetic rename failure")
            rename(source, dest)
        with patch.object(installer.os, "rename", side_effect=interrupted):
            with self.assertRaises(OSError):
                self.run_install()
        self.assertEqual(installer.manifest(self.skills / "alpha"), original)
        self.assertFalse((self.skills / "beta").exists())
        snapshot, = self.backup.iterdir()
        self.assertEqual(installer.manifest(snapshot / "alpha"), original)
        self.assertFalse((self.skills / ".ai-berkshire-install.lock").exists())

    def test_finder_cache_excluded_from_source_but_preserved_in_backup(self):
        (self.source / ".DS_Store").write_bytes(b"root cache")
        (self.source / "alpha/.DS_Store").write_bytes(b"source cache")
        (self.skills / "alpha/.DS_Store").write_bytes(b"old cache")
        self.run_install()
        snapshot, = self.backup.iterdir()
        self.assertEqual((snapshot / "alpha/.DS_Store").read_bytes(), b"old cache")
        self.assertFalse((self.skills / "alpha/.DS_Store").exists())
        self.assertFalse((self.skills / ".DS_Store").exists())

    def test_finder_cache_symlink_refused(self):
        (self.source / "alpha/.DS_Store").symlink_to(self.skills / "alpha/SKILL.md")
        with self.assertRaises(ValueError):
            self.run_install()
        self.assertFalse(self.backup.exists())

    def test_missing_guard_refused(self):
        (self.source / "beta/SKILL.md").write_text("---\nname: beta\n---\ninvalid")
        with self.assertRaises(ValueError):
            self.run_install()
        self.assertFalse(self.backup.exists())


if __name__ == "__main__":
    unittest.main()
