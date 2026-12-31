import io
import json
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import app_config
import content
import crash_analyzer
import instance_manager
import mod_manager
import modpack_manager


class Temp(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def add_mod(self, name, project="", data=b"x"):
        (self.root / "mods").mkdir(exist_ok=True)
        (self.root / "mods" / name).write_bytes(data)
        if project:
            content.record(self.root, name, project, project)


class ContentTests(Temp):
    def test_disable_delete_and_installed_ids(self):
        self.add_mod("a-1.jar", "aaa")
        self.assertEqual(content.installed_projects(self.root), {"aaa"})
        item = content.list_items(self.root, "mod")[0]
        content.set_enabled(item, False)
        item = content.list_items(self.root, "mod")[0]
        self.assertFalse(item.enabled)
        self.assertEqual(item.project_id, "aaa")
        content.delete(self.root, item)
        self.assertEqual(content.installed_projects(self.root), set())

    def test_old_version_is_replaced(self):
        self.add_mod("a-1.jar", "aaa")
        self.add_mod("a-2.jar", "aaa")
        content.remove_other_versions(self.root, "mod", "aaa", "a-2.jar")
        self.assertEqual([i.path.name for i in content.list_items(self.root, "mod")], ["a-2.jar"])

    def test_update_keeps_a_disabled_mod_disabled(self):
        self.add_mod("a-1.jar.disabled")
        content.record(self.root, "a-1.jar", "aaa", "A")
        item = content.list_items(self.root, "mod")[0]
        update = content.Update(item, "2", "https://example.com/a-2.jar", "a-2.jar", {})
        with patch.object(mod_manager, "download_file", lambda url, target, *a, **k: Path(target).write_bytes(b"2")):
            content.apply_update(self.root, "mod", update)
        items = content.list_items(self.root, "mod")
        self.assertEqual([(i.path.name, i.project_id) for i in items], [("a-2.jar.disabled", "aaa")])

    def test_update_rejects_path_in_filename(self):
        self.add_mod("a-1.jar")
        item = content.list_items(self.root, "mod")[0]
        update = content.Update(item, "2", "https://example.com/x", "../evil.jar", {})
        with self.assertRaises(ValueError):
            content.apply_update(self.root, "mod", update)


class MechanicsTests(Temp):
    def test_client_overrides_replace_overrides(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("overrides/config/a.txt", "server")
            archive.writestr("client-overrides/config/a.txt", "client")
        with zipfile.ZipFile(buffer) as archive:
            modpack_manager._extract_overrides(archive, self.root)
        self.assertEqual((self.root / "config" / "a.txt").read_text(), "client")

    def test_unchanged_worlds_are_not_archived_twice(self):
        profile = {"id": "p", "instance_key": "p"}
        saves = self.root / "profiles" / "p" / "saves" / "World"
        saves.mkdir(parents=True)
        (saves / "level.dat").write_bytes(b"1")
        first = instance_manager.backup_saves(self.root, profile)
        time.sleep(1.1)
        self.assertEqual(instance_manager.backup_saves(self.root, profile), first)

    def test_old_crash_report_is_ignored(self):
        reports = self.root / "crash-reports"
        reports.mkdir()
        (reports / "old.txt").write_text("java.lang.OutOfMemoryError")
        report = crash_analyzer.analyze(self.root, since=time.time() + 10)
        self.assertNotEqual(report["title"], "Not enough RAM")

    def test_config_survives_garbage(self):
        path = self.root / "config.json"
        path.write_text(json.dumps({"ram_gb": "lots", "window_width": 5}))
        config = app_config.Config(path)
        self.assertEqual((config["ram_gb"], config["window_width"]), (4, 320))
        path.write_text("not json")
        self.assertTrue(app_config.Config(path).warning)


if __name__ == "__main__":
    unittest.main()
