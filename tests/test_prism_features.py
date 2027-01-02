import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import config_files
import content
import mod_check
import modpack_manager
import pack_export


def fabric_jar(path: Path, mod_id: str, depends=(), nested=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as jar:
        jar.writestr("fabric.mod.json", json.dumps({
            "id": mod_id, "depends": {name: "*" for name in depends},
            "jars": [{"file": f"META-INF/jars/{n}.jar"} for n in nested]}))
        for name in nested:
            with tempfile.TemporaryDirectory() as temp:
                inner = Path(temp) / "inner.jar"
                fabric_jar(inner, name)
                jar.write(inner, f"META-INF/jars/{name}.jar")


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.mods = self.root / "mods"


class DependencyCheckTests(Base):
    def test_reports_missing_disabled_and_duplicate_mods(self):
        fabric_jar(self.mods / "a.jar", "a", ["minecraft", "fabricloader", "fabric", "lib", "inside"], ["inside"])
        fabric_jar(self.mods / "lib.jar.disabled", "lib")
        fabric_jar(self.mods / "b.jar", "b")
        fabric_jar(self.mods / "b-old.jar", "b")
        report = mod_check.analyze(self.root, "Fabric")
        self.assertEqual(list(report.missing), ["fabric"])
        self.assertEqual(list(report.disabled), ["lib"])
        self.assertEqual(list(report.duplicates), ["b"])

    def test_forge_metadata_and_wrong_loader(self):
        self.mods.mkdir()
        with zipfile.ZipFile(self.mods / "f.jar", "w") as jar:
            jar.writestr("META-INF/mods.toml", '[[mods]]\nmodId="f"\n[[dependencies.f]]\nmodId="curios"\n'
                         'mandatory=true\n[[dependencies.f]]\nmodId="jei"\nmandatory=false\n')
        if mod_check.tomllib:
            self.assertEqual(list(mod_check.analyze(self.root, "Forge").missing), ["curios"])
        self.assertEqual(len(mod_check.analyze(self.root, "Fabric").wrong_loader), 1)

    def test_missing_ids_are_resolved_to_projects(self):
        report = mod_check.Report(missing={"fabric": [], "nothing": []})
        projects = {"fabric-api": {"id": "P7", "title": "Fabric API", "project_type": "mod"}}
        with patch.object(mod_check, "_project", projects.get), \
                patch.object(content, "lookup_hashes", lambda hashes: {}):
            found, unresolved = mod_check.resolve(self.root, report)
        self.assertEqual(found, [{"id": "P7", "title": "Fabric API"}])
        self.assertEqual(unresolved, ["nothing"])


class PackExportTests(Base):
    def test_exported_pack_can_be_imported_again(self):
        fabric_jar(self.mods / "known.jar", "known")
        fabric_jar(self.mods / "own.jar", "own")
        fabric_jar(self.mods / "off.jar.disabled", "off")
        (self.root / "config").mkdir()
        (self.root / "config" / "a.toml").write_text("x=1")
        digest = content.sha1(self.mods / "known.jar")
        answer = {digest: {"files": [{"url": "https://cdn.modrinth.com/data/x/known.jar",
                                      "hashes": {"sha1": digest}}]}}
        profile = {"name": "P", "game_version": "1.21.1", "loader": "Fabric",
                   "version": "fabric-loader-0.16.0-1.21.1"}
        target = self.root / "p.mrpack"
        with patch.object(content, "lookup_hashes", lambda hashes: answer):
            counts = pack_export.export_mrpack(self.root, profile, target, "My pack")
        self.assertEqual(counts, {"linked": 1, "bundled": 2})
        with zipfile.ZipFile(target) as archive:
            manifest = modpack_manager._read_manifest(archive)
            self.assertEqual(modpack_manager._pack_runtime(manifest), ("1.21.1", "Fabric", "0.16.0"))
            self.assertEqual([f["path"] for f in manifest["files"]], ["mods/known.jar"])
            modpack_manager._extract_overrides(archive, self.root / "out")
        self.assertTrue((self.root / "out" / "mods" / "own.jar").is_file())
        self.assertTrue((self.root / "out" / "config" / "a.toml").is_file())


class ConfigFileTests(Base):
    def test_saving_keeps_format_and_the_first_original(self):
        path = self.root / "config" / "a.json"
        path.parent.mkdir()
        path.write_bytes(b'\xef\xbb\xbf{\r\n"a": 1\r\n}')
        text, newline, encoding = config_files.read(path)
        config_files.write(path, text.replace("1", "2"), newline, encoding)
        config_files.write(path, text.replace("1", "3"), newline, encoding)
        self.assertEqual(path.read_bytes(), b'\xef\xbb\xbf{\r\n"a": 3\r\n}')
        self.assertEqual(config_files.backup_path(path).read_bytes(), b'\xef\xbb\xbf{\r\n"a": 1\r\n}')
        self.assertEqual(config_files.list_configs(self.root), ["config/a.json"])
        self.assertTrue(config_files.syntax_error("a.json", "{"))
        self.assertFalse(config_files.syntax_error("a.json", text))


if __name__ == "__main__":
    unittest.main()
