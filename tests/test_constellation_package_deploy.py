import json
import os
import tempfile
import textwrap
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import bgs_tools.constellation.main as constellation_main
from bgs_tools.constellation.packaging import PackagingError, archive_path, deploy_folder, deploy_package, deploy_zip


class DeployTestCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.temp_root = Path(self._temp.name)
        self.package_root = self.temp_root / "build" / "package"
        self.dest = self.temp_root / "mo2" / "MyMod - Development"
        self.dest.mkdir(parents=True)

        scripts = self.package_root / "Scripts" / "Source"
        scripts.mkdir(parents=True)
        (self.package_root / "Scripts" / "New.pex").write_text("pex", encoding="utf-8")
        (scripts / "New.psc").write_text("psc", encoding="utf-8")


class DeployFolderTests(DeployTestCase):
    def test_merge_copies_package_and_preserves_unmanaged_and_stale_files(self):
        (self.dest / "MyMod.esm").write_text("ck-owned", encoding="utf-8")
        stale_scripts = self.dest / "Scripts"
        stale_scripts.mkdir()
        (stale_scripts / "Orphaned.pex").write_text("stale", encoding="utf-8")

        deploy_folder(self.package_root, self.dest, mode="merge")

        self.assertEqual("pex", (self.dest / "Scripts" / "New.pex").read_text(encoding="utf-8"))
        self.assertTrue((self.dest / "Scripts" / "Source" / "New.psc").is_file())
        self.assertEqual("ck-owned", (self.dest / "MyMod.esm").read_text(encoding="utf-8"))
        self.assertTrue((stale_scripts / "Orphaned.pex").is_file())

    def test_mirror_replaces_managed_entries_and_preserves_unmanaged_files(self):
        (self.dest / "MyMod.esm").write_text("ck-owned", encoding="utf-8")
        (self.dest / "meta.ini").write_text("mo2", encoding="utf-8")
        stale_scripts = self.dest / "Scripts"
        stale_scripts.mkdir()
        (stale_scripts / "Orphaned.pex").write_text("stale", encoding="utf-8")

        deploy_folder(self.package_root, self.dest, mode="mirror")

        self.assertTrue((self.dest / "Scripts" / "New.pex").is_file())
        self.assertFalse((self.dest / "Scripts" / "Orphaned.pex").exists())
        self.assertEqual("ck-owned", (self.dest / "MyMod.esm").read_text(encoding="utf-8"))
        self.assertEqual("mo2", (self.dest / "meta.ini").read_text(encoding="utf-8"))

    @unittest.skipUnless(os.name == "nt", "Windows directory junctions")
    def test_mirror_replaces_junction_without_touching_its_target(self):
        import _winapi

        shared = self.temp_root / "Shared Scripts"
        shared.mkdir()
        (shared / "Original.pex").write_text("original", encoding="utf-8")
        scripts = self.dest / "Scripts"
        _winapi.CreateJunction(str(shared), str(scripts))

        deploy_folder(self.package_root, self.dest, mode="mirror")

        self.assertEqual("original", (shared / "Original.pex").read_text(encoding="utf-8"))
        self.assertFalse((shared / "New.pex").exists())
        self.assertFalse((scripts / "Original.pex").exists())
        self.assertEqual("pex", (scripts / "New.pex").read_text(encoding="utf-8"))

    @unittest.skipUnless(os.name == "nt", "Windows directory junctions")
    def test_mirror_replaces_dangling_junction(self):
        import _winapi

        missing = self.temp_root / "Removed"
        missing.mkdir()
        scripts = self.dest / "Scripts"
        _winapi.CreateJunction(str(missing), str(scripts))
        missing.rmdir()

        deploy_folder(self.package_root, self.dest, mode="mirror")

        self.assertFalse(missing.exists())
        self.assertTrue((scripts / "New.pex").is_file())

    def test_creates_missing_destination(self):
        new_dest = self.temp_root / "not" / "yet" / "there"

        deploy_folder(self.package_root, new_dest, mode="merge")

        self.assertTrue((new_dest / "Scripts" / "New.pex").is_file())


class DeployZipTests(DeployTestCase):
    def test_creates_versioned_archive_with_contents_at_root(self):
        dist_dir = self.temp_root / "dist"

        archive_path = deploy_zip(self.package_root, dist_dir, "MyMod", "1.2.3")

        self.assertEqual(str(dist_dir / "MyMod-1.2.3.zip"), archive_path)
        with zipfile.ZipFile(archive_path) as archive:
            names = set(archive.namelist())
        self.assertIn("Scripts/New.pex", names)
        self.assertIn("Scripts/Source/New.psc", names)

    def test_overwrites_existing_archive(self):
        dist_dir = self.temp_root / "dist"
        deploy_zip(self.package_root, dist_dir, "MyMod", "1.2.3")
        (self.package_root / "extra.txt").write_text("new", encoding="utf-8")

        archive_path = deploy_zip(self.package_root, dist_dir, "MyMod", "1.2.3")

        with zipfile.ZipFile(archive_path) as archive:
            self.assertIn("extra.txt", archive.namelist())

    def test_returns_archive_path_for_same_arguments(self):
        dist_dir = self.temp_root / "dist"

        written = deploy_zip(self.package_root, dist_dir, "MyMod", "1.2.3")

        self.assertEqual(archive_path(dist_dir, "MyMod", "1.2.3"), written)
        self.assertTrue(Path(written).is_file())

    def test_missing_version_raises(self):
        with self.assertRaisesRegex(PackagingError, "version"):
            deploy_zip(self.package_root, self.temp_root / "dist", "MyMod", None)


class DeployPackageTests(DeployTestCase):
    def test_unknown_target_type_raises(self):
        with self.assertRaisesRegex(PackagingError, "Unknown deploy target type"):
            deploy_package(self.package_root, {"type": "ftp", "dest": "x"}, "MyMod")


class PackageModeEndToEndTests(unittest.TestCase):
    def build_project(self, temp_dir):
        project_root = Path(temp_dir)
        source_root = project_root / "src" / "papyrus"
        dev_root = project_root / ".dev"
        mo2_mod = project_root / "mo2_mod"
        sfse = project_root / "SFSE" / "Plugins"

        source_root.mkdir(parents=True)
        dev_root.mkdir()
        mo2_mod.mkdir()
        sfse.mkdir(parents=True)

        (project_root / "fake-compiler.exe").write_text("fake compiler", encoding="utf-8")
        (sfse / "plugin.dll").write_text("dll", encoding="utf-8")
        (mo2_mod / "MyMod.esm").write_text("esm", encoding="utf-8")
        (mo2_mod / "MyMod.esp").write_text("esp", encoding="utf-8")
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
            "compiler_path": str(project_root / "fake-compiler.exe"),
            "import_dir": [],
            "build_dir": str(project_root / "build"),
            "auto_create_dirs": True,
            "assets_dir": str(project_root / "assets"),
            "assets": [str(mo2_mod / "MyMod.esm"), str(mo2_mod / "MyMod.esp")],
            "package": {
                "name": "MyMod",
                "extras": [{"src": "SFSE", "dest": "SFSE"}],
            },
            "deploy": {
                "dev": {"type": "folder", "dest": str(project_root / "deploy_dev")},
                "dist": {"type": "zip", "dest": "dist", "version": "1.2.3"},
            },
        }
        config_path = dev_root / "project.json"
        config_path.write_text(json.dumps(config), encoding="utf-8")
        return project_root, config_path

    def run_main(self, project_root, config_path, argv=()):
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
                constellation_main.main(["--config", str(config_path), *argv])
        finally:
            os.chdir(original_cwd)

    def test_dev_target_deploys_managed_trees_without_plugins(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root, config_path = self.build_project(temp_dir)
            dev_dest = project_root / "deploy_dev"
            dev_dest.mkdir()
            (dev_dest / "MyMod.esm").write_text("ck-owned", encoding="utf-8")

            self.run_main(project_root, config_path)

            self.assertTrue((dev_dest / "Scripts" / "TestQuestScript.pex").is_file())
            self.assertTrue((dev_dest / "Scripts" / "Source" / "TestQuestScript.psc").is_file())
            self.assertTrue((dev_dest / "SFSE" / "Plugins" / "plugin.dll").is_file())
            # The CK-owned plugin at the destination is never touched by a dev deploy.
            self.assertEqual("ck-owned", (dev_dest / "MyMod.esm").read_text(encoding="utf-8"))
            self.assertFalse((dev_dest / "optional").exists())
            # Plugins are never written back to the repository.
            self.assertFalse((project_root / "assets").exists())

    def test_dist_target_zips_package_with_plugin_routing(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root, config_path = self.build_project(temp_dir)

            self.run_main(project_root, config_path, ["--target", "dist"])

            archive_path = project_root / "dist" / "MyMod-1.2.3.zip"
            self.assertTrue(archive_path.is_file())
            with zipfile.ZipFile(archive_path) as archive:
                names = set(archive.namelist())
            self.assertIn("Scripts/TestQuestScript.pex", names)
            self.assertIn("Scripts/Source/TestQuestScript.psc", names)
            self.assertIn("SFSE/Plugins/plugin.dll", names)
            self.assertIn("MyMod.esm", names)
            self.assertIn("optional/MyMod.esp", names)
            self.assertNotIn("MyMod.esp", names)
            # The dev destination is untouched by a dist build.
            self.assertFalse((project_root / "deploy_dev").exists())
            # Plugins are read from the MO2 folder, never written back to the repo.
            self.assertFalse((project_root / "assets").exists())
            self.assertTrue((project_root / "mo2_mod" / "MyMod.esm").is_file())

    def test_dist_target_fails_hard_on_missing_plugin_asset(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root, config_path = self.build_project(temp_dir)
            (project_root / "mo2_mod" / "MyMod.esm").unlink()

            with self.assertRaises(SystemExit) as raised:
                self.run_main(project_root, config_path, ["--target", "dist"])

            self.assertEqual(1, raised.exception.code)
            self.assertFalse((project_root / "dist").exists())


if __name__ == "__main__":
    unittest.main()
