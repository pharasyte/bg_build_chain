import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bgs_tools.constellation.config.resolver import resolve_config


class _ResolveResult:
    def __init__(self, build_config, output, exit_code):
        self.build_config = build_config
        self.output = output
        self.exit_code = exit_code


class PackageConfigTestCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.temp_root = Path(self._temp.name)
        self.dev_dest = self.temp_root / "mo2" / "MyMod - Development"

    def resolve(self, config, argv=(), project_name="pkg_project"):
        project_root = self.temp_root / project_name
        dev_root = project_root / ".dev"
        dev_root.mkdir(parents=True, exist_ok=True)
        config_path = dev_root / "project.json"
        config_path.write_text(json.dumps(config), encoding="utf-8")

        original_cwd = os.getcwd()
        output = io.StringIO()
        build_config = None
        exit_code = None
        try:
            os.chdir(project_root)
            with patch("builtins.input", side_effect=AssertionError("input should not be called")):
                with contextlib.redirect_stdout(output):
                    try:
                        build_config = resolve_config(["--config", str(config_path), *argv])
                    except SystemExit as exc:
                        exit_code = exc.code
        finally:
            os.chdir(original_cwd)

        return _ResolveResult(build_config, output.getvalue(), exit_code)

    def package_config(self, **overrides):
        config = {
            "auto_create_dirs": True,
            "import_dir": [],
            "deploy": {
                "dev": {"type": "folder", "dest": str(self.dev_dest)},
                "dist": {"type": "zip", "dest": "dist", "version": "1.0.0"},
            },
        }
        config.update(overrides)
        return config


class LegacyModeTests(PackageConfigTestCase):
    def test_legacy_config_resolves_unchanged(self):
        output_dir = self.temp_root / "legacy_out"
        output_dir.mkdir()
        extras = [{"src": "a", "dest": "b", "remove_dest": True}]

        result = self.resolve(
            {
                "import_dir": [],
                "output_dir": str(output_dir),
                "copy_source_to": str(output_dir / "Source"),
                "extras": extras,
            }
        )

        self.assertIsNone(result.exit_code)
        config = result.build_config
        self.assertFalse(config.package_mode)
        self.assertEqual(str(output_dir), config.output_dir)
        self.assertEqual(str(output_dir / "Source"), config.copy_source_to)
        self.assertEqual(extras, config.extras)
        self.assertIsNone(config.package_root)
        self.assertIsNone(config.deploy_target)

    def test_target_flag_rejected_without_deploy_section(self):
        output_dir = self.temp_root / "legacy_out2"
        output_dir.mkdir()

        result = self.resolve({"import_dir": [], "output_dir": str(output_dir)}, ["--target", "dev"])

        self.assertEqual(1, result.exit_code)
        self.assertIn("require a 'deploy' section", result.output)


class PackageModeTests(PackageConfigTestCase):
    def test_package_mode_redirects_outputs_into_package_tree(self):
        result = self.resolve(
            self.package_config(
                output_dir=str(self.temp_root / "ignored_out"),
                extras=[{"src": "x", "dest": "y"}],
                package={"extras": [{"src": "SFSE", "dest": "SFSE"}]},
            )
        )

        self.assertIsNone(result.exit_code)
        config = result.build_config
        self.assertTrue(config.package_mode)
        self.assertEqual("dev", config.target)
        self.assertEqual(os.path.join(config.build_dir, "package"), config.package_root)
        self.assertEqual(os.path.join(config.package_root, "Scripts"), config.output_dir)
        self.assertEqual(os.path.join(config.output_dir, "Source"), config.copy_source_to)
        self.assertEqual([], config.extras)
        self.assertEqual([{"src": "SFSE", "dest": "SFSE"}], config.package_extras)
        self.assertIn("'output_dir' is ignored", result.output)
        self.assertIn("'extras' is ignored", result.output)

    def test_dev_target_defaults_merge_and_creates_dest(self):
        result = self.resolve(self.package_config())

        config = result.build_config
        self.assertEqual("merge", config.deploy_target["mode"])
        self.assertTrue(self.dev_dest.is_dir())

    def test_package_name_defaults_to_project_directory(self):
        result = self.resolve(self.package_config(), project_name="my_mod")
        self.assertEqual("my_mod", result.build_config.package_name)

        result = self.resolve(self.package_config(package={"name": "CoolMod"}))
        self.assertEqual("CoolMod", result.build_config.package_name)

    def test_dist_target_resolves_relative_dest_without_creating_it(self):
        result = self.resolve(self.package_config(), ["--target", "dist"], project_name="dist_project")

        config = result.build_config
        self.assertEqual("dist", config.target)
        expected_dest = str(self.temp_root / "dist_project" / "dist")
        self.assertEqual(expected_dest, config.deploy_target["dest"])
        self.assertFalse(os.path.exists(expected_dest))

    def test_deploy_mode_flag_overrides_configured_mode(self):
        result = self.resolve(self.package_config(), ["--deploy-mode", "mirror"])
        self.assertEqual("mirror", result.build_config.deploy_target["mode"])


class PackageModeErrorTests(PackageConfigTestCase):
    def test_unknown_target_errors(self):
        config = self.package_config()
        del config["deploy"]["dist"]

        result = self.resolve(config, ["--target", "dist"])

        self.assertEqual(1, result.exit_code)
        self.assertIn("not defined", result.output)

    def test_deploy_mode_rejected_for_zip_target(self):
        result = self.resolve(self.package_config(), ["--target", "dist", "--deploy-mode", "mirror"])

        self.assertEqual(1, result.exit_code)
        self.assertIn("only applies to folder", result.output)

    def test_mode_key_rejected_on_zip_target(self):
        config = self.package_config()
        config["deploy"]["dist"]["mode"] = "merge"

        result = self.resolve(config, ["--target", "dist"])

        self.assertEqual(1, result.exit_code)
        self.assertIn("only applies to folder targets", result.output)

    def test_remove_dest_rejected_in_package_extras(self):
        result = self.resolve(
            self.package_config(package={"extras": [{"src": "a", "dest": "b", "remove_dest": True}]})
        )

        self.assertEqual(1, result.exit_code)
        self.assertIn("remove_dest", result.output)

    def test_invalid_deploy_type_errors(self):
        config = self.package_config()
        config["deploy"]["dev"]["type"] = "ftp"

        result = self.resolve(config)

        self.assertEqual(1, result.exit_code)
        self.assertIn("invalid type", result.output)

    def test_zip_target_without_version_errors(self):
        config = self.package_config()
        del config["deploy"]["dist"]["version"]

        result = self.resolve(config, ["--target", "dist"])

        self.assertEqual(1, result.exit_code)
        self.assertIn("requires a 'version'", result.output)

    def test_missing_dest_errors(self):
        config = self.package_config()
        del config["deploy"]["dev"]["dest"]

        result = self.resolve(config)

        self.assertEqual(1, result.exit_code)
        self.assertIn("requires a 'dest'", result.output)


if __name__ == "__main__":
    unittest.main()
