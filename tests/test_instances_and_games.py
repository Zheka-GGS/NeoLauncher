import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import game_manager
import instance_manager
import launcher_core


class InstanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / "versions" / "1.21.1").mkdir(parents=True)
        patcher = patch.object(launcher_core, "installed_versions", return_value=["1.21.1"])
        patcher.start()
        self.addCleanup(patcher.stop)

    def names(self):
        return sorted(p["name"] for p in instance_manager.list_profiles(self.root))

    def test_instances_of_one_version_are_isolated(self):
        a = instance_manager.create_instance(self.root, "A", "1.21.1", "1.21.1", "Vanilla")
        b = instance_manager.create_instance(self.root, "B", "1.21.1", "1.21.1", "Vanilla")
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(self.names(), ["A", "B"])

    def test_deleting_an_instance_keeps_the_shared_version(self):
        a = instance_manager.create_instance(self.root, "A", "1.21.1", "1.21.1", "Vanilla")
        instance_manager.create_instance(self.root, "B", "1.21.1", "1.21.1", "Vanilla")
        instance_manager.remove_profile(self.root, a["id"])
        self.assertEqual(self.names(), ["B"])
        self.assertTrue((self.root / "versions" / "1.21.1").is_dir())

    def test_rename_keeps_profiles_listed(self):
        instance_manager.rename_profile(self.root, "1.21.1", "My world")
        self.assertEqual(self.names(), ["My world"])

    def test_duplicate_is_listed(self):
        source = instance_manager.list_profiles(self.root)[0]
        instance_manager.duplicate_profile(self.root, source, "Copy")
        self.assertIn("Copy", self.names())


class GameTests(unittest.TestCase):
    def test_output_exit_code_and_stop(self):
        with tempfile.TemporaryDirectory() as temp:
            games = game_manager.GameManager()
            games.start("a", [sys.executable, "-c", "print('hi'); raise SystemExit(3)"], temp)
            lines, exits = [], []
            for _ in range(100):
                new_lines, new_exits = games.poll()
                lines += new_lines
                exits += new_exits
                if exits:
                    break
                time.sleep(0.05)
            self.assertEqual((lines, exits[0].return_code), (["hi"], 3))

            games.start("b", [sys.executable, "-c", "import time; time.sleep(60)"], temp)
            games.stop("b")
            for _ in range(100):
                _, exits = games.poll()
                if exits:
                    break
                time.sleep(0.05)
            self.assertTrue(exits[0].stopped_by_user)


class JavaTests(unittest.TestCase):
    def test_year_based_versions_need_java_25(self):
        self.assertEqual(launcher_core.recommended_java_version("26.1"), "25")


if __name__ == "__main__":
    unittest.main()
