import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bgs_tools.constellation.config.resolver import resolve_config


class GameResolutionTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.temp_root = Path(self._temp.name)
        self.output_dir = self.temp_root / "out"

    def resolve(self, extra_config=None, argv=(), omit=()):
        project_root = self.temp_root / "project"
        dev_root = project_root / ".dev"
        dev_root.mkdir(parents=True, exist_ok=True)
        config = {"import_dir": [], "output_dir": str(self.output_dir)}
        config.update(extra_config or {})
        for key in omit:
            config.pop(key)
        config_path = dev_root / "project.json"
        config_path.write_text(json.dumps(config), encoding="utf-8")

        original_cwd = os.getcwd()
        output = io.StringIO()
        try:
            os.chdir(project_root)
            with patch("builtins.input", side_effect=AssertionError("input should not be called")):
                with contextlib.redirect_stdout(output):
                    try:
                        return resolve_config(["--config", str(config_path), *argv]), None, output.getvalue()
                    except SystemExit as exc:
                        return None, exc.code, output.getvalue()
        finally:
            os.chdir(original_cwd)

    def test_game_defaults_to_starfield(self):
        self.output_dir.mkdir()
        build_config, exit_code, _ = self.resolve()
        self.assertIsNone(exit_code)
        self.assertEqual(build_config.game, "starfield")

    def test_project_declares_skyrim(self):
        self.output_dir.mkdir()
        build_config, exit_code, _ = self.resolve({"game": "skyrim"})
        self.assertIsNone(exit_code)
        self.assertEqual(build_config.game, "skyrim")

    def test_argument_overrides_project_game(self):
        self.output_dir.mkdir()
        build_config, exit_code, _ = self.resolve({"game": "starfield"}, argv=["--game", "skyrim"])
        self.assertIsNone(exit_code)
        self.assertEqual(build_config.game, "skyrim")

    def test_unknown_game_exits_before_creating_directories(self):
        build_config, exit_code, output = self.resolve({"game": "fallout4", "auto_create_dirs": True})
        self.assertIsNone(build_config)
        self.assertEqual(exit_code, 1)
        self.assertIn("Unknown game 'fallout4'", output)
        self.assertFalse(self.output_dir.exists())

    def test_non_string_game_exits_with_unknown_game(self):
        build_config, exit_code, output = self.resolve({"game": ["skyrim"]})
        self.assertIsNone(build_config)
        self.assertEqual(exit_code, 1)
        self.assertIn("Unknown game ['skyrim']", output)

    def test_non_starfield_game_without_output_dir_exits(self):
        with patch("bgs_tools.constellation.config.resolver.verify_or_create_directory", side_effect=AssertionError("no directory may be created")):
            build_config, exit_code, output = self.resolve({"game": "skyrim", "auto_create_dirs": True}, omit=("output_dir",))
        self.assertIsNone(build_config)
        self.assertEqual(exit_code, 1)
        self.assertIn("Game 'skyrim' has no default output directory", output)


if __name__ == "__main__":
    unittest.main()
