import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import content
import instance_manager
import launcher_core


class DataSafetyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / "versions").mkdir()
        patcher = patch.object(launcher_core, "installed_versions", lambda root: [])
        patcher.start()
        self.addCleanup(patcher.stop)

    def instance(self, name="A"):
        record = instance_manager.create_instance(self.root, name, "1.21.1", "1.21.1", "Fabric")
        profile = next(p for p in instance_manager.list_profiles(self.root) if p["id"] == record["id"])
        return profile, instance_manager.profile_directory(self.root, profile)

    def test_empty_saves_do_not_rotate_backups_out(self):
        profile, directory = self.instance()
        self.assertIsNone(instance_manager.backup_saves(self.root, profile))
        self.assertEqual(list((self.root / "backups").glob("*.zip")), [])

    def test_uninstall_keeps_files_the_launcher_did_not_make(self):
        profile, directory = self.instance()
        backups = self.root / "backups"
        backups.mkdir()
        (backups / "holiday-photos.zip").write_bytes(b"mine")
        (backups / f"{profile['id']}-saves-20260101-000000.zip").write_bytes(b"ours")
        (self.root / "java" / "my-project").mkdir(parents=True)
        (self.root / "java" / "openjdk-21-windows-x64").mkdir()
        (self.root / "profiles" / "not-ours").mkdir()
        instance_manager.remove_launcher_data(self.root)
        self.assertEqual([p.name for p in backups.iterdir()], ["holiday-photos.zip"])
        self.assertEqual([p.name for p in (self.root / "java").iterdir()], ["my-project"])
        self.assertEqual([p.name for p in (self.root / "profiles").iterdir()], ["not-ours"])
        self.assertFalse(directory.exists())

    def test_failed_reinstall_brings_the_instance_back(self):
        profile, directory = self.instance()
        (directory / "world.dat").write_bytes(b"world")
        with self.assertRaises(RuntimeError):
            with instance_manager.set_aside(self.root, profile):
                self.assertFalse(directory.exists())
                raise RuntimeError("network down")
        self.assertEqual((directory / "world.dat").read_bytes(), b"world")
        self.assertEqual([p["name"] for p in instance_manager.list_profiles(self.root)], ["A"])

    def test_loader_build_is_read_from_the_installed_id(self):
        self.assertEqual(launcher_core.loader_build("fabric-loader-0.15.0-1.21.1", "1.21.1", "Fabric"), "0.15.0")
        self.assertEqual(launcher_core.loader_build("1.20.1-forge-47.2.0", "1.20.1", "Forge"), "47.2.0")
        self.assertEqual(launcher_core.loader_build("neoforge-21.1.5", "1.21.1", "NeoForge"), "21.1.5")
        self.assertIsNone(launcher_core.loader_build("1.21.1", "1.21.1", "Vanilla"))

    def test_snapshot_ids_with_spaces_are_accepted(self):
        self.assertTrue(launcher_core.is_version_id("1.14 Pre-Release 1"))
        self.assertFalse(launcher_core.is_version_id("../x"))

    def test_reinstalling_a_disabled_mod_leaves_one_file(self):
        mods = self.root / "mods"
        mods.mkdir()
        (mods / "a.jar.disabled").write_bytes(b"old")
        content.record(self.root, "a.jar", "project", "A")
        (mods / "a.jar").write_bytes(b"new")
        content.remove_other_versions(self.root, "mod", "project", "a.jar")
        self.assertEqual([p.name for p in mods.iterdir()], ["a.jar"])


if __name__ == "__main__":
    unittest.main()
