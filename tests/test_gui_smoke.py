"""Opens the real window off-screen. Skipped where PyQt6 is not installed."""

import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HAS_DEPS = all(importlib.util.find_spec(name) for name in ("PyQt6", "minecraft_launcher_lib"))


@unittest.skipUnless(HAS_DEPS, "PyQt6 or minecraft-launcher-lib is not installed")
class GuiSmokeTest(unittest.TestCase):
    def test_window_pages_search_and_game(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import minecraft_launcher_lib
        from PyQt6.QtWidgets import QApplication

        import gui
        import instance_manager
        import launcher_core
        import mod_manager
        import modpack_manager
        import theme

        # API that automatic Java selection relies on.
        self.assertTrue(callable(minecraft_launcher_lib.runtime.get_executable_path))
        self.assertTrue(callable(minecraft_launcher_lib.runtime.install_jvm_runtime))

        app = QApplication.instance() or QApplication([])
        type(self).app = app  # must outlive the cleanup that closes the window
        app.setStyleSheet(theme.app_stylesheet())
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
        hit = {"project_id": "abc", "title": "Sodium", "slug": "sodium", "versions": ["1.21.1"],
               "categories": ["fabric"], "description": "x", "downloads": 5, "author": "a"}
        fake_game = [sys.executable, "-c", "print('hello'); import time; time.sleep(60)"]

        for target, name, value in (
            (gui, "CONFIG_FILE", config),
            (gui.requests, "get", lambda *a, **k: SimpleNamespace(status_code=404)),
            (launcher_core, "installed_versions", lambda root: ["1.21.1"]),
            (launcher_core, "available_versions", lambda version_type="release": ["1.21.1"]),
            (launcher_core, "resolve_java", lambda *a, **k: sys.executable),
            (launcher_core, "build_command", lambda *a, **k: fake_game),
            (mod_manager, "search_mods", lambda *a, **k: [dict(hit)]),
            (modpack_manager, "search_modpacks", lambda *a, **k: [dict(hit)]),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

        errors = []
        patcher = patch.object(gui.NeoLauncherApp, "_on_task_error",
                               lambda self, message, modal=True: errors.append(message))
        patcher.start()
        self.addCleanup(patcher.stop)

        def wait(condition, seconds=15):
            end = time.time() + seconds
            while time.time() < end and not condition():
                app.processEvents()
                time.sleep(0.02)
            self.assertTrue(condition(), errors)

        record = instance_manager.create_instance(game, "Survival", "1.21.1", "1.21.1", "Fabric")
        window = gui.NeoLauncherApp()
        self.addCleanup(window.close)
        window.show()
        wait(lambda: window.remote_versions)
        for page in ("home", "profiles", "mods", "packs", "java", "updates", "achievements", "settings"):
            window._show_page(page)
            app.processEvents()
        window._select_profile(record["id"])
        window._search_mods()
        wait(lambda: not window._mod_loading)
        window._toggle_console()

        window._launch_game()
        wait(lambda: window.games.is_running(record["id"]))
        self.assertIn("STOP", window.play_button.text())
        window._launch_game()
        wait(lambda: not window.games.running())
        self.assertIn("PLAY", window.play_button.text())
        self.assertEqual(errors, [])

        screenshots = os.environ.get("NEO_SCREENSHOTS")
        if screenshots:
            Path(screenshots).mkdir(parents=True, exist_ok=True)
            for page in ("home", "profiles", "mods", "packs", "java", "updates", "achievements", "settings"):
                window._show_page(page)
                app.processEvents()
                window.grab().save(str(Path(screenshots) / f"{page}.png"))


if __name__ == "__main__":
    unittest.main()
