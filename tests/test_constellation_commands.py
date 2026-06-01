import json
import os
import shutil
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

import bgs_tools.constellation.main as constellation_main
from bgs_tools.constellation.commands import CommandConfigError, CommandHookError, normalize_commands, run_commands

REPO_ROOT = Path(__file__).resolve().parents[1]
SFSE_BUILD_SCRIPT = REPO_ROOT / "scripts" / "build-sfse.ps1"


def _powershell():
    return shutil.which("pwsh") or shutil.which("powershell")


class CommandConfigTests(unittest.TestCase):
    def test_normalize_commands_accepts_supported_shapes_and_aliases(self):
        hooks = normalize_commands(
            {
                "start": "echo start",
                "pre_compile": ["tool", "--flag"],
                "post_compile": {
                    "name": "Build native plugin",
                    "cwd": "sfse",
                    "command": ["powershell", "-NoProfile", "-File", "scripts/build.ps1"],
                    "env": {"BUILD_MODE": "release"},
                },
            }
        )

        self.assertEqual("echo start", hooks["start"][0].command)
        self.assertEqual(["tool", "--flag"], hooks["post_preprocess"][0].command)
        self.assertEqual("Build native plugin", hooks["post_compile"][0].name)
        self.assertEqual("release", hooks["post_compile"][0].env["BUILD_MODE"])

    def test_normalize_commands_rejects_unknown_hooks(self):
        with self.assertRaises(CommandConfigError):
            normalize_commands({"after_everything": "echo nope"})

    def test_run_commands_raises_on_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            hooks = normalize_commands(
                {
                    "start": {
                        "command": [sys.executable, "-c", "import sys; sys.exit(5)"],
                    }
                }
            )

            with self.assertRaises(CommandHookError):
                run_commands(hooks, "start", temp_dir)


class CommandLifecycleTests(unittest.TestCase):
    @unittest.skipUnless(_powershell(), "PowerShell is not available")
    def test_hooks_wrap_compile_and_post_compile_artifacts_are_copied(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            source_root = project_root / "src" / "papyrus"
            sfse_source = project_root / "SFSE" / "Plugins"
            dev_root = project_root / ".dev"
            output_dir = project_root / "out"
            source_mirror = project_root / "deploy" / "Scripts" / "Source"
            native_source = project_root / "dist" / "SFSE"
            native_dest = project_root / "deploy" / "SFSE"
            build_dir = project_root / "build"
            compiler_path = project_root / "fake-compiler.exe"
            config_path = dev_root / "project.json"

            source_root.mkdir(parents=True)
            sfse_source.mkdir(parents=True)
            dev_root.mkdir()
            output_dir.mkdir()
            compiler_path.write_text("fake compiler", encoding="utf-8")
            (sfse_source / "Plugin.dll").write_text("dll", encoding="utf-8")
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
                "output_dir": str(output_dir),
                "copy_source_to": str(source_mirror),
                "build_dir": str(build_dir),
                "commands": {
                    "start": _python_event_command("start"),
                    "post_preprocess": _python_event_command("post_preprocess"),
                    "post_compile": {
                        "name": "Stage SFSE artifacts",
                        "command": [
                            _powershell(),
                            "-NoProfile",
                            "-ExecutionPolicy",
                            "Bypass",
                            "-File",
                            str(SFSE_BUILD_SCRIPT),
                            "-ProjectRoot",
                            str(project_root),
                            "-Clean",
                            "-RequireArtifacts",
                        ],
                    },
                    "post_build": _python_event_command("post_build"),
                },
                "extras": [
                    {
                        "src": str(native_source),
                        "dest": str(native_dest),
                        "remove_dest": True,
                    }
                ],
            }
            config_path.write_text(json.dumps(config), encoding="utf-8")

            def fake_compile_build_items(build_items, *unused_args, on_success=None, **unused_kwargs):
                del unused_args, unused_kwargs
                _append_event(project_root, "compile")
                for item in build_items:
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

            events = (project_root / "events.log").read_text(encoding="utf-8").splitlines()
            self.assertEqual(["start", "post_preprocess", "compile", "post_build"], events)
            self.assertTrue((source_mirror / "TestQuestScript.psc").exists())
            self.assertTrue((native_dest / "Plugins" / "Plugin.dll").exists())


def _python_event_command(event_name):
    return [sys.executable, "-c", f"from pathlib import Path; Path('events.log').open('a', encoding='utf-8').write('{event_name}\\n')"]


def _append_event(project_root, event_name):
    with (project_root / "events.log").open("a", encoding="utf-8") as event_file:
        event_file.write(f"{event_name}\n")


if __name__ == "__main__":
    unittest.main()
