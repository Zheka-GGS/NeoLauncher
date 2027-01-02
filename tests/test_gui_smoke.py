"""Opens the real window off-screen. Skipped where PyQt6 is not installed."""

import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HAS_DEPS = all(importlib.util.find_spec(name) for name in ("PyQt6", "minecraft_launcher_lib"))

HIT = {"project_id": "AANobbMI", "title": "Sodium", "slug": "sodium", "author": "jellysquid3",
       "description": "The fastest rendering optimization mod for Minecraft.", "downloads": 90_000_000}


@unittest.skipUnless(HAS_DEPS, "PyQt6 or minecraft-launcher-lib is not installed")
class GuiSmokeTest(unittest.TestCase):
    def test_every_page_search_install_and_game(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import minecraft_launcher_lib
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QApplication

        import content
        import launcher_import
        import instance_manager
        import launcher_core
        import mod_manager
        import modpack_manager
        from ui import checks, style, window as window_module
        from ui.export_dialog import ExportDialog
        from ui.import_dialog import ImportDialog
        from ui.instance import InstanceDialog
        from ui.library import NewInstanceDialog

        # APIs the launcher relies on.
        self.assertTrue(callable(minecraft_launcher_lib.runtime.get_executable_path))
        self.assertTrue(callable(minecraft_launcher_lib.runtime.install_jvm_runtime))
        self.assertTrue(callable(minecraft_launcher_lib.mod_loader.get_mod_loader("fabric").get_loader_versions))

        app = QApplication.instance() or QApplication([])
        type(self).app = app  # must outlive the cleanup that closes the window
        app.setStyle("Fusion")
        app.setStyleSheet(style.stylesheet())
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        game = root / "mc"
        (game / "versions").mkdir(parents=True)
        config = root / "config.json"
        config.write_text(json.dumps({
            "game_dir": str(game), "username": "Tester",
            "background_music": False, "easter_egg_sound": False,
        }), encoding="utf-8")
        fake_game = [sys.executable, "-c", "print('hello', flush=True); import time; time.sleep(60)"]

        def fake_install(project_id, version, loader, directory, progress=None, kind="mod", **extra):
            mods = Path(directory) / "mods"
            mods.mkdir(parents=True, exist_ok=True)
            (mods / "sodium.jar").write_bytes(b"jar")
            content.record(directory, "sodium.jar", project_id, extra.get("title", project_id))

        for target, name, value in (
            (window_module, "CONFIG_FILE", config),
            (window_module.requests, "get", lambda *a, **k: SimpleNamespace(status_code=404)),
            (launcher_core, "installed_versions", lambda root: ["1.21.1"]),
            (launcher_core, "available_versions", lambda version_type="release": ["1.21.1", "1.20.4"]),
            (launcher_core, "loader_versions", lambda loader, version: ["0.16.0"]),
            (launcher_core, "resolve_java", lambda *a, **k: sys.executable),
            (launcher_core, "build_command", lambda *a, **k: fake_game),
            (mod_manager, "search_mods", lambda *a, **k: [dict(HIT)]),
            (mod_manager, "fetch_project", lambda project_id: {"description": "Fast.", "body": "Details"}),
            (mod_manager, "install_mod", fake_install),
            (mod_manager, "fetch_project_versions", lambda *a, **k: [{"id": "ver1", "version_number": "0.6.0",
                                                                      "game_versions": ["1.21.1"]}]),
            (modpack_manager, "search_modpacks", lambda *a, **k: [dict(HIT, project_id="pack1", title="Pack")]),
            (modpack_manager, "list_pack_versions",
             lambda project_id: [{"id": "v1", "version_number": "1.0", "game_versions": ["1.21.1"]}]),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

        errors = []
        for target, name, value in (
            (window_module.MainWindow, "error", lambda self, message: errors.append(message)),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch("ui.browse.confirm", lambda *a: True)
        patcher.start()
        self.addCleanup(patcher.stop)

        def wait(condition, seconds=15):
            end = time.time() + seconds
            while time.time() < end and not condition():
                app.processEvents()
                time.sleep(0.02)
            self.assertTrue(condition(), errors)

        screenshots = os.environ.get("NEO_SCREENSHOTS")

        def shot(widget, name):
            for _ in range(10):
                app.processEvents()
                time.sleep(0.02)
            if screenshots:
                Path(screenshots).mkdir(parents=True, exist_ok=True)
                widget.grab().save(str(Path(screenshots) / f"{name}.png"))

        first = instance_manager.create_instance(game, "Survival", "1.21.1", "1.21.1", "Fabric")
        for name, loader in (("Create mod", "NeoForge"), ("Vanilla", "Vanilla"), ("Skyblock", "Forge")):
            instance_manager.create_instance(game, name, "1.21.1", "1.21.1", loader)

        window = window_module.MainWindow()
        self.addCleanup(window.close)
        window.resize(1280, 800)
        window.show()
        window.select(first["id"])
        window.reload()
        self.assertEqual(len(window.profiles), 4)
        shot(window, "library")

        # Catalog: search, open details, install, see it marked installed.
        browse = window.pages["browse"]
        window.show_page("browse")
        wait(lambda: browse.results.count() == 1)
        browse.results.setCurrentRow(0)
        wait(lambda: "Details" in browse.description.toPlainText())
        browse.install()
        wait(lambda: not window.busy_label and browse.is_installed(HIT))
        self.assertEqual(window.profile(first["id"])["mods_count"], 1)
        browse.toggle_queued()
        self.assertEqual(list(browse.queue), [HIT["project_id"]])
        wait(lambda: browse.versions.count() == 2)
        shot(window, "browse")
        browse.clear_queue()
        browse.set_kind("modpack")
        wait(lambda: browse.results.count() == 1)
        browse.results.setCurrentRow(0)
        wait(lambda: browse.versions.count() == 1)

        for name in ("account", "settings", "achievements"):
            window.show_page(name)
            shot(window, name)
        window.show_page("account")
        account = window.pages["account"]
        skin = root / "skin.png"
        from ui.skin_view import default_skin
        self.assertTrue(default_skin().save(str(skin)))
        self.assertTrue(account.figure.set_skin(str(skin), True))
        account.figure.yaw = 2.4
        shot(window, "skin_back")

        # Another launcher's setup is found in a folder the user picks.
        other = root / "other" / "instances" / "Old pack"
        (other / ".minecraft" / "mods").mkdir(parents=True)
        (other / ".minecraft" / "mods" / "old.jar").write_bytes(b"jar")
        (other / "mmc-pack.json").write_text(json.dumps({"components": [
            {"uid": "net.minecraft", "version": "1.20.1"}, {"uid": "net.minecraftforge", "version": "47.2.0"}]}))
        with patch.object(launcher_import, "scan", lambda *a: launcher_import.scan_folder(root / "other")):
            importer = ImportDialog(window)
            importer.show()
            wait(lambda: importer.list.count() == 1)
        self.assertEqual((importer.version.text(), importer.loader.currentText()), ("1.20.1", "Forge"))
        shot(importer, "import")
        importer.close()

        settings = window.pages["settings"]
        for index in range(settings.tabs.count()):
            settings.tabs.setCurrentIndex(index)
            app.processEvents()

        # Instance manager: disable the mod through the checkbox.
        dialog = InstanceDialog(window, window.profile(first["id"]), "content")
        dialog.show()
        self.assertEqual(dialog.table.rowCount(), 1)
        shot(dialog, "instance")
        dialog.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
        self.assertTrue((window.profile_dir(first_profile := window.profile(first["id"])) / "mods" / "sodium.jar.disabled").is_file())
        for index in range(dialog.tabs.count()):
            dialog.tabs.setCurrentIndex(index)
            app.processEvents()
        # Config editor: edit, save, original kept.
        config_dir = window.profile_dir(first_profile) / "config"
        config_dir.mkdir()
        (config_dir / "sodium-options.json").write_text('{\n  "quality": true,\n  "distance": 12\n}\n')
        dialog = InstanceDialog(window, window.profile(first["id"]), "configs")
        dialog.show()
        editor = dialog.configs
        editor.files.setCurrentRow(0)
        editor.editor.selectAll()
        editor.editor.insertPlainText('{\n  "quality": false,\n  "distance": 16\n}\n')
        self.assertTrue(editor.modified)
        editor.save()
        self.assertFalse(editor.modified)
        self.assertIn("16", (config_dir / "sodium-options.json").read_text())
        shot(dialog, "configs")
        dialog.close()

        # Dependency check finds a mod that needs a missing library.
        needy = window.profile_dir(first_profile) / "mods" / "needy.jar"
        with zipfile.ZipFile(needy, "w") as jar:
            jar.writestr("fabric.mod.json", json.dumps({"id": "needy", "depends": {"cloth-config2": "*"}}))
        reports = []
        with patch.object(checks, "show", lambda window, profile, report, *a, **k: reports.append(report)):
            checks.check(window, window.profile(first["id"]))
            wait(lambda: reports)
        self.assertEqual(list(reports[0].missing), ["cloth-config2"])
        needy.unlink()

        export = ExportDialog(window, window.profile(first["id"]))
        export.show()
        shot(export, "create_modpack")
        with patch.object(content, "lookup_hashes", lambda hashes: {}), \
                patch.object(launcher_core, "loader_build", lambda *a: "0.16.0"):
            export.export(str(root / "pack.mrpack"))
            wait(lambda: not window.busy_label)
        self.assertTrue((root / "pack.mrpack").is_file())

        new = NewInstanceDialog(window)
        new.show()
        wait(lambda: new.versions.count() == 2)
        new.loader.setCurrentText("Fabric")
        wait(lambda: new.build.count() == 2)
        shot(new, "new_instance")
        new.close()

        # Play and stop.
        window.show_page("library")
        library = window.pages["library"]
        library.play()
        wait(lambda: window.games.is_running(first_profile["id"]))
        self.assertEqual(library.play_button.text(), "STOP")
        wait(lambda: "hello" in window.log_view.toPlainText())
        shot(window, "running")
        library.play()
        wait(lambda: not window.games.running())
        self.assertEqual(library.play_button.text(), "PLAY")
        window.show_page("log")
        self.assertIn("hello", window.log_view.toPlainText())
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
