import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from bgs_tools.constellation.config.resolver import get_project_imports, resolve_import_dirs


class ImportResolutionTestCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.temp_root = Path(self._temp.name)

    def make_project(self, name, config, source_folder="src\\papyrus"):
        project_dir = self.temp_root / name
        (project_dir / ".dev").mkdir(parents=True)
        (project_dir / source_folder).mkdir(parents=True)
        (project_dir / ".dev" / "project.json").write_text(json.dumps(config), encoding="utf-8")
        return project_dir

    def resolve(self, project_dir):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            imports = get_project_imports(str(project_dir))
        return imports, output.getvalue()


class ImportRootResolutionTests(ImportResolutionTestCase):
    def test_deployed_dev_source_preferred_when_present(self):
        dev_dest = self.temp_root / "mo2" / "Dep - Development"
        deployed_source = dev_dest / "Scripts" / "Source"
        deployed_source.mkdir(parents=True)
        project_dir = self.make_project(
            "dep", {"deploy": {"dev": {"type": "folder", "dest": str(dev_dest)}}}
        )

        imports, output = self.resolve(project_dir)

        self.assertEqual([str(deployed_source)], imports)
        self.assertIn("using dev deploy source", output)

    def test_relative_dev_dest_resolves_against_dependency_root(self):
        project_dir = self.make_project(
            "dep", {"deploy": {"dev": {"type": "folder", "dest": "deploy_dev"}}}
        )
        deployed_source = project_dir / "deploy_dev" / "Scripts" / "Source"
        deployed_source.mkdir(parents=True)

        imports, _ = self.resolve(project_dir)

        self.assertEqual([str(deployed_source)], imports)

    def test_missing_deployed_source_falls_back_to_raw_source(self):
        dev_dest = self.temp_root / "mo2" / "Never Built - Development"
        project_dir = self.make_project(
            "dep", {"deploy": {"dev": {"type": "folder", "dest": str(dev_dest)}}}
        )

        imports, output = self.resolve(project_dir)

        self.assertEqual([str(project_dir / "src" / "papyrus")], imports)
        self.assertIn("using raw source", output)

    def test_legacy_copy_source_to_used_when_present(self):
        mirror = self.temp_root / "mo2" / "Legacy - Development" / "Scripts" / "Source"
        mirror.mkdir(parents=True)
        project_dir = self.make_project("dep", {"copy_source_to": str(mirror)})

        imports, output = self.resolve(project_dir)

        self.assertEqual([str(mirror)], imports)
        self.assertIn("using copy_source_to mirror", output)

    def test_missing_copy_source_to_falls_back_to_raw_source(self):
        project_dir = self.make_project(
            "dep", {"copy_source_to": str(self.temp_root / "nowhere")}
        )

        imports, _ = self.resolve(project_dir)

        self.assertEqual([str(project_dir / "src" / "papyrus")], imports)

    def test_dev_deploy_takes_precedence_over_copy_source_to(self):
        dev_dest = self.temp_root / "mo2" / "Dep - Development"
        deployed_source = dev_dest / "Scripts" / "Source"
        deployed_source.mkdir(parents=True)
        mirror = self.temp_root / "mo2" / "Old Mirror"
        mirror.mkdir(parents=True)
        project_dir = self.make_project(
            "dep",
            {
                "deploy": {"dev": {"type": "folder", "dest": str(dev_dest)}},
                "copy_source_to": str(mirror),
            },
        )

        imports, _ = self.resolve(project_dir)

        self.assertEqual([str(deployed_source)], imports)

    def test_custom_folder_used_for_raw_source(self):
        project_dir = self.make_project("dep", {"folder": "scripts"}, source_folder="scripts")

        imports, _ = self.resolve(project_dir)

        self.assertEqual([str(project_dir / "scripts")], imports)

    def test_missing_project_config_errors_clearly(self):
        missing_dir = self.temp_root / "renamed_away"

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            with self.assertRaises(SystemExit) as raised:
                get_project_imports(str(missing_dir))

        self.assertEqual(1, raised.exception.code)
        self.assertIn(str(missing_dir), output.getvalue())
        self.assertIn("import_projects", output.getvalue())


class DiamondResolutionTests(ImportResolutionTestCase):
    def test_diamond_resolves_dependency_through_deployed_source_once(self):
        dev_dest = self.temp_root / "mo2" / "Lib - Development"
        deployed_source = dev_dest / "Scripts" / "Source"
        deployed_source.mkdir(parents=True)
        lib_dir = self.make_project(
            "lib", {"deploy": {"dev": {"type": "folder", "dest": str(dev_dest)}}}
        )
        middle_dir = self.make_project("middle", {"import_projects": [str(lib_dir)]})

        config = {"import_dir": [], "import_projects": [str(lib_dir), str(middle_dir)]}
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            import_dirs = resolve_import_dirs(config)

        self.assertEqual(1, import_dirs.count(str(deployed_source)))
        self.assertIn(str(middle_dir / "src" / "papyrus"), import_dirs)
        self.assertNotIn(str(lib_dir / "src" / "papyrus"), import_dirs)


if __name__ == "__main__":
    unittest.main()
