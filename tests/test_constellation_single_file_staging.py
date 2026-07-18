import json
import os
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

import bgs_tools.constellation.main as constellation_main


NAMESPACED_SOURCE = textwrap.dedent(
    """
    ScriptName pharasyte:iiab:gameplay:ExampleQuest Extends Quest

    Event OnQuestInit()
    EndEvent
    """
).lstrip()

PLAIN_SOURCE = textwrap.dedent(
    """
    ScriptName ExampleQuest Extends Quest

    Event OnQuestInit()
    EndEvent
    """
).lstrip()


class SingleFileStagingTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.project_root = Path(self._temp.name) / "project"
        self.dev_dest = self.project_root / "deploy_dev"
        (self.project_root / ".dev").mkdir(parents=True)

        self.config_path = self.project_root / ".dev" / "project.json"
        self.config_path.write_text(
            json.dumps(
                {
                    "folder": "src/papyrus",
                    "compiler_path": str(self.project_root / "fake-compiler.exe"),
                    "import_dir": [],
                    "build_dir": str(self.project_root / "build"),
                    "auto_create_dirs": True,
                    "deploy": {"dev": {"type": "folder", "dest": str(self.dev_dest)}},
                }
            ),
            encoding="utf-8",
        )
        (self.project_root / "fake-compiler.exe").write_text("fake compiler", encoding="utf-8")

    def write_source(self, relative_path, content):
        path = self.project_root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def run_main(self, extra_argv):
        compiled = []

        def fake_compile_build_items(build_items, import_dir, output_dir, *unused_args, on_success=None, **unused_kwargs):
            del unused_args, unused_kwargs
            for item in build_items:
                compiled.append(item.staged_path)
                Path(output_dir, Path(item.staged_path).stem + ".pex").write_text("pex", encoding="utf-8")
                if on_success:
                    on_success(item)
            return []

        original_cwd = os.getcwd()
        try:
            os.chdir(self.project_root)
            with patch.object(constellation_main, "compile_build_items", side_effect=fake_compile_build_items):
                constellation_main.main(["--config", str(self.config_path), *extra_argv])
        finally:
            os.chdir(original_cwd)

        return compiled

    def test_namespaced_file_in_source_folder_keeps_namespace_directories(self):
        source = self.write_source("src/papyrus/pharasyte/iiab/gameplay/ExampleQuest.psc", NAMESPACED_SOURCE)

        compiled = self.run_main(["--file", str(source)])

        expected_staged = self.project_root / "build" / "src" / "pharasyte" / "iiab" / "gameplay" / "ExampleQuest.psc"
        self.assertEqual([str(expected_staged)], compiled)

    def test_namespaced_file_mirrors_to_nested_path_without_stray_root_copy(self):
        source = self.write_source("src/papyrus/pharasyte/iiab/gameplay/ExampleQuest.psc", NAMESPACED_SOURCE)

        self.run_main(["--file", str(source)])

        mirror_root = self.dev_dest / "Scripts" / "Source"
        self.assertTrue((mirror_root / "pharasyte" / "iiab" / "gameplay" / "ExampleQuest.psc").is_file())
        self.assertFalse((mirror_root / "ExampleQuest.psc").exists())

    def test_relative_file_argument_resolves_the_same_way(self):
        self.write_source("src/papyrus/pharasyte/iiab/gameplay/ExampleQuest.psc", NAMESPACED_SOURCE)

        compiled = self.run_main(["--file", os.path.join("src", "papyrus", "pharasyte", "iiab", "gameplay", "ExampleQuest.psc")])

        expected_staged = self.project_root / "build" / "src" / "pharasyte" / "iiab" / "gameplay" / "ExampleQuest.psc"
        self.assertEqual([str(expected_staged)], compiled)

    def test_out_of_tree_namespaced_file_stages_from_its_script_name(self):
        outside = Path(self._temp.name) / "elsewhere" / "ExampleQuest.psc"
        outside.parent.mkdir(parents=True)
        outside.write_text(NAMESPACED_SOURCE, encoding="utf-8")

        compiled = self.run_main(["--file", str(outside)])

        expected_staged = self.project_root / "build" / "src" / "pharasyte" / "iiab" / "gameplay" / "ExampleQuest.psc"
        self.assertEqual([str(expected_staged)], compiled)

    def test_non_namespaced_file_stages_flat(self):
        source = self.write_source("src/papyrus/ExampleQuest.psc", PLAIN_SOURCE)

        compiled = self.run_main(["--file", str(source)])

        expected_staged = self.project_root / "build" / "src" / "ExampleQuest.psc"
        self.assertEqual([str(expected_staged)], compiled)

    def test_out_of_tree_non_namespaced_file_stages_flat(self):
        outside = Path(self._temp.name) / "elsewhere" / "ExampleQuest.psc"
        outside.parent.mkdir(parents=True)
        outside.write_text(PLAIN_SOURCE, encoding="utf-8")

        compiled = self.run_main(["--file", str(outside)])

        expected_staged = self.project_root / "build" / "src" / "ExampleQuest.psc"
        self.assertEqual([str(expected_staged)], compiled)

    def test_custom_folder_config_is_honored(self):
        self.config_path.write_text(
            json.dumps(
                {
                    "folder": "scripts",
                    "compiler_path": str(self.project_root / "fake-compiler.exe"),
                    "import_dir": [],
                    "build_dir": str(self.project_root / "build"),
                    "auto_create_dirs": True,
                    "deploy": {"dev": {"type": "folder", "dest": str(self.dev_dest)}},
                }
            ),
            encoding="utf-8",
        )
        source = self.write_source("scripts/pharasyte/iiab/gameplay/ExampleQuest.psc", NAMESPACED_SOURCE)

        compiled = self.run_main(["--file", str(source)])

        expected_staged = self.project_root / "build" / "src" / "pharasyte" / "iiab" / "gameplay" / "ExampleQuest.psc"
        self.assertEqual([str(expected_staged)], compiled)


if __name__ == "__main__":
    unittest.main()
