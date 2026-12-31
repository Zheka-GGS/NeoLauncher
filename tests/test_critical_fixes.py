import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import launcher_core
import instance_manager
import achievements
import skin_manager
import modpack_manager
from instance_manager import backup_saves


class DummyMinecraftLibrary:
    class command:
        @staticmethod
        def get_minecraft_command(version, game_dir, options):
            return ["java", "-jar", "minecraft.jar"]


class LauncherCoreTests(unittest.TestCase):
    def test_recommended_java_version(self):
        self.assertEqual(launcher_core.recommended_java_version("1.16.5"), "8")
        self.assertEqual(launcher_core.recommended_java_version("1.20.4"), "17")
        self.assertEqual(launcher_core.recommended_java_version("1.21.1"), "21")
        self.assertEqual(launcher_core.recommended_java_version("1.20.5"), "21")

    def test_profile_directory_rejects_empty_identifier(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(ValueError):
                launcher_core.profile_directory(temp_dir, "___")

    def test_build_command_rejects_invalid_window_size(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(launcher_core, "_library", return_value=DummyMinecraftLibrary):
                with patch.object(launcher_core, "java_executable", return_value="java"):
                    with self.assertRaises(ValueError):
                        launcher_core.build_command(
                            "1.21.1",
                            temp_dir,
                            "Player",
                            4,
                            width=100,
                            height=100,
                        )

    def test_build_command_rejects_unbalanced_jvm_quotes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(launcher_core, "_library", return_value=DummyMinecraftLibrary):
                with patch.object(launcher_core, "java_executable", return_value="java"):
                    with self.assertRaises(ValueError):
                        launcher_core.build_command(
                            "1.21.1",
                            temp_dir,
                            "Player",
                            4,
                            jvm_args='-Dname="unterminated',
                        )


class InstanceManagerTests(unittest.TestCase):
    def test_backup_saves_uses_timestamped_archive(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            profile = {
                "id": "test-profile",
                "instance_key": "test-profile",
            }
            instance_dir = root / "profiles" / "test-profile"
            saves_dir = instance_dir / "saves"
            saves_dir.mkdir(parents=True)
            (saves_dir / "level.dat").write_bytes(b"save")

            archive = backup_saves(root, profile)

            self.assertTrue(archive.is_file())
            self.assertRegex(archive.name, r"^test-profile-saves-\d{8}-\d{6}\.zip$")

    def test_manual_profile_record_is_not_treated_as_modpack(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            records = [{
                "id": "1.21.1",
                "name": "Vanilla",
                "version": "1.21.1",
                "game_version": "1.21.1",
                "loader": "Vanilla",
                "kind": "version",
            }]
            instance_manager._write_registry(root, records)

            read_back = instance_manager._read_registry(root)
            self.assertEqual(read_back[0]["kind"], "version")

    def test_registry_rejects_symlink_target(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            registry = instance_manager.registry_path(root)
            target = root / "target.json"
            target.write_text("[]", encoding="utf-8")
            try:
                registry.symlink_to(target)
            except OSError:
                self.skipTest("Symlinks are unavailable")

            with self.assertRaises(RuntimeError):
                instance_manager._write_registry(root, [])


class AchievementTests(unittest.TestCase):
    def test_tracks_invalid_stat(self):
        config = {"stats": {}, "achievements": []}
        engine = achievements.AchievementEngine(config, lambda: None)
        with self.assertRaises(KeyError):
            engine.track("unknown_stat")

    def test_corrupted_stat_is_handled(self):
        config = {"stats": {"launches": "broken"}, "achievements": []}
        engine = achievements.AchievementEngine(config, lambda: None)
        _, _, unlocked, _ = engine.progress(achievements.ACHIEVEMENTS_BY_ID["first_launch"])
        self.assertFalse(unlocked)


class SkinTests(unittest.TestCase):
    def test_skin_rejects_missing_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            missing = Path(temp_dir) / "missing.png"
            with self.assertRaises(ValueError):
                skin_manager.validate_skin(missing)


class ModpackTests(unittest.TestCase):
    def test_unsafe_modpack_path_is_rejected(self):
        for unsafe in ("../secret.txt", "/absolute.txt", "C:/secret.txt", "mods/../secret.jar"):
            with self.assertRaises(ValueError):
                modpack_manager._safe_relative_path(unsafe)


if __name__ == "__main__":
    unittest.main()
