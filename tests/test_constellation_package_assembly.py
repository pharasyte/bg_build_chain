import json
import os
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

import bgs_tools.constellation.main as constellation_main
from bgs_tools.constellation.packaging import PackagingError, assemble_extras, assemble_plugins


class PackageAssemblyTestCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.temp_root = Path(self._temp.name)
        self.project_root = self.temp_root / "project"
        self.package_root = self.temp_root / "build" / "package"
        self.project_root.mkdir()
        self.package_root.mkdir(parents=True)


class AssembleExtrasTests(PackageAssemblyTestCase):
    def test_copies_directory_tree_into_package(self):
        sfse = self.project_root / "SFSE" / "Plugins"
        sfse.mkdir(parents=True)
        (sfse / "plugin.dll").write_text("dll", encoding="utf-8")

        assemble_extras([{"src": "SFSE", "dest": "SFSE"}], self.package_root, self.project_root)

        self.assertEqual("dll", (self.package_root / "SFSE" / "Plugins" / "plugin.dll").read_text(encoding="utf-8"))

    def test_copies_file_creating_parent_directories(self):
        source_file = self.project_root / "readme.txt"
        source_file.write_text("hello", encoding="utf-8")

        assemble_extras(
            [{"src": str(source_file), "dest": os.path.join("docs", "readme.txt")}],
            self.package_root,
            self.project_root,
        )

        self.assertEqual("hello", (self.package_root / "docs" / "readme.txt").read_text(encoding="utf-8"))

    def test_rejects_absolute_dest(self):
        (self.project_root / "a.txt").write_text("a", encoding="utf-8")

        with self.assertRaisesRegex(PackagingError, "must be relative"):
            assemble_extras([{"src": "a.txt", "dest": str(self.temp_root / "b.txt")}], self.package_root, self.project_root)

    def test_rejects_dest_escaping_package_root(self):
        (self.project_root / "a.txt").write_text("a", encoding="utf-8")

        with self.assertRaisesRegex(PackagingError, "escapes the package root"):
            assemble_extras([{"src": "a.txt", "dest": os.path.join("..", "b.txt")}], self.package_root, self.project_root)

    def test_missing_src_raises(self):
        with self.assertRaisesRegex(PackagingError, "does not exist"):
            assemble_extras([{"src": "missing", "dest": "missing"}], self.package_root, self.project_root)


class AssemblePluginsTests(PackageAssemblyTestCase):
    def make_asset(self, name):
        asset = self.temp_root / "mo2_mod" / name
        asset.parent.mkdir(exist_ok=True)
        asset.write_text(name, encoding="utf-8")
        return str(asset)

    def test_esm_goes_to_package_root_and_esp_to_optional(self):
        esm = self.make_asset("MyMod.esm")
        esp = self.make_asset("MyMod.esp")

        assemble_plugins([esm, esp], self.package_root)

        self.assertTrue((self.package_root / "MyMod.esm").is_file())
        self.assertTrue((self.package_root / "optional" / "MyMod.esp").is_file())
        self.assertFalse((self.package_root / "MyMod.esp").exists())

    def test_other_extensions_go_to_package_root(self):
        other = self.make_asset("MyMod.ba2")

        assemble_plugins([other], self.package_root)

        self.assertTrue((self.package_root / "MyMod.ba2").is_file())

    def test_missing_asset_raises(self):
        with self.assertRaisesRegex(PackagingError, "does not exist"):
            assemble_plugins([str(self.temp_root / "gone.esm")], self.package_root)


class PackageModeMainTests(unittest.TestCase):
    def test_compile_output_and_mirrored_source_land_in_package_tree(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            source_root = project_root / "src" / "papyrus"
            dev_root = project_root / ".dev"
            build_dir = project_root / "build"
            dev_dest = project_root / "mo2" / "MyMod - Development"
            compiler_path = project_root / "fake-compiler.exe"
            config_path = dev_root / "project.json"

            source_root.mkdir(parents=True)
            dev_root.mkdir()
            compiler_path.write_text("fake compiler", encoding="utf-8")
            (source_root / "TestQuestScript.psc").write_text(
                textwrap.dedent(
                    """
                    ScriptName TestQuestScript Extends Quest

                    Event OnQuestInit()
                    EndEvent
                    """
                ).lstrip(),
                encoding="utf-8",
            )

            config = {
                "folder": "src/papyrus",
                "compiler_path": str(compiler_path),
                "import_dir": [],
                "build_dir": str(build_dir),
                "auto_create_dirs": True,
                "deploy": {
                    "dev": {"type": "folder", "dest": str(dev_dest)},
                },
            }
            config_path.write_text(json.dumps(config), encoding="utf-8")

            def fake_compile_build_items(build_items, import_dir, output_dir, *unused_args, on_success=None, **unused_kwargs):
                del unused_args, unused_kwargs
                for item in build_items:
                    stem = Path(item.staged_path).stem
                    Path(output_dir, f"{stem}.pex").write_text("pex", encoding="utf-8")
                    if on_success:
                        on_success(item)
                return []

            original_cwd = os.getcwd()
            try:
                os.chdir(project_root)
                with patch.object(constellation_main, "compile_build_items", side_effect=fake_compile_build_items):
                    constellation_main.main(["--config", str(config_path)])
            finally:
                os.chdir(original_cwd)

            package_root = build_dir / "package"
            self.assertTrue((package_root / "Scripts" / "TestQuestScript.pex").is_file())
            self.assertTrue((package_root / "Scripts" / "Source" / "TestQuestScript.psc").is_file())


if __name__ == "__main__":
    unittest.main()
