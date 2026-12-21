import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import launcher_core
from instance_manager import backup_saves


class DummyMinecraftLibrary:
    class command:
        @staticmethod
        def get_minecraft_command(version, game_dir, options):
            return ["java", "-jar", "minecraft.jar"]


class LauncherCoreTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
