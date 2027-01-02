import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import launcher_core
import launcher_import


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def version(self, name, data, root=None):
        folder = (root or self.root) / "versions" / name
        folder.mkdir(parents=True)
        (folder / f"{name}.json").write_text(data if isinstance(data, str) else json.dumps(data))


class DetectionTests(Base):
    def test_broken_version_does_not_hide_the_others(self):
        self.version("1.20.1", {"id": "1.20.1"})
        self.version("broken", "{not json")
        self.assertEqual(launcher_core.installed_versions(self.root), ["1.20.1"])

    def test_custom_named_version_is_recognised(self):
        self.version("Forge 1.20.1", {"libraries": [{"name": "net.minecraftforge:fmlloader:1.20.1-47.2.0"}]})
        self.assertEqual(launcher_core.describe_version(self.root / "versions", "Forge 1.20.1"),
                         ("1.20.1", "Forge", "47.2.0"))

    def test_scan_and_copy_leave_the_original_alone(self):
        source = self.root / "mc"
        self.version("1.20.1", {}, source)
        self.version("fabric-loader-0.15.0-1.20.1", {
            "inheritsFrom": "1.20.1", "libraries": [{"name": "net.fabricmc:fabric-loader:0.15.0"}]}, source)
        (source / "saves" / "World").mkdir(parents=True)
        (source / "saves" / "World" / "level.dat").write_bytes(b"w")
        found = launcher_import.scan_minecraft(source)
        self.assertEqual([(f.game_version, f.loader, f.build) for f in found], [("1.20.1", "Fabric", "0.15.0")])
        target = self.root / "instance"
        self.assertEqual(launcher_import.copy_data(found[0].data_dir, target), 1)
        self.assertTrue((source / "saves" / "World" / "level.dat").is_file())


class LoaderJavaTests(Base):
    def test_installer_gets_a_downloaded_java(self):
        runtime = {}
        calls = {}

        def install(game, root, **kwargs):
            calls.update(kwargs)
            self.version("1.20.1-forge-47.2.0", {})
            return "1.20.1-forge-47.2.0"

        library = SimpleNamespace(
            install=SimpleNamespace(install_minecraft_version=lambda *a, **k: None),
            runtime=SimpleNamespace(
                get_executable_path=lambda component, root: runtime.get(component),
                install_jvm_runtime=lambda component, root, **k: runtime.update({component: "/rt/java"})),
            mod_loader=SimpleNamespace(get_mod_loader=lambda name: SimpleNamespace(install=install)),
        )
        with patch.object(launcher_core, "_library", lambda: library):
            result = launcher_core.install_profile("1.20.1", "Forge", self.root)
        self.assertEqual(result, "1.20.1-forge-47.2.0")
        self.assertEqual(calls["java"], "/rt/java")

    def test_failed_installer_leaves_no_half_version(self):
        def install(game, root, **kwargs):
            self.version("1.20.1-forge-47.2.0", {})
            raise FileNotFoundError("java")

        library = SimpleNamespace(
            install=SimpleNamespace(install_minecraft_version=lambda *a, **k: None),
            runtime=SimpleNamespace(get_executable_path=lambda *a: "/rt/java"),
            mod_loader=SimpleNamespace(get_mod_loader=lambda name: SimpleNamespace(install=install)),
        )
        with patch.object(launcher_core, "_library", lambda: library):
            with self.assertRaises(FileNotFoundError):
                launcher_core.install_profile("1.20.1", "Forge", self.root)
        self.assertEqual(launcher_core.installed_versions(self.root), [])


if __name__ == "__main__":
    unittest.main()
