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
from bgs_tools.constellation.config.resolver import resolve_config
from bgs_tools.constellation.packaging.operations import copy_extras
from bgs_tools.constellation.resources import write_sfse_build_script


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

    def test_run_commands_sets_context_variable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            hooks = normalize_commands({"start": _dump_environment_command("env.json")})

            run_commands(hooks, "start", temp_dir, context={"CONSTELLATION_TEST_VALUE": "from-context"})

            environment = _read_environment(Path(temp_dir) / "env.json")
            self.assertEqual("from-context", environment["CONSTELLATION_TEST_VALUE"])

    def test_run_commands_removes_context_variable_set_to_none(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            hooks = normalize_commands({"start": _dump_environment_command("env.json")})

            with patch.dict(os.environ, {"CONSTELLATION_TEST_INHERITED": "parent"}):
                run_commands(hooks, "start", temp_dir, context={"CONSTELLATION_TEST_INHERITED": None})

            environment = _read_environment(Path(temp_dir) / "env.json")
            self.assertNotIn("CONSTELLATION_TEST_INHERITED", environment)

    def test_run_commands_context_overrides_static_env(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            hooks = normalize_commands(
                {
                    "start": {
                        "command": _dump_environment_command("env.json"),
                        "env": {"CONSTELLATION_TEST_VALUE": "from-static-env"},
                    }
                }
            )

            run_commands(hooks, "start", temp_dir, context={"CONSTELLATION_TEST_VALUE": "from-context"})

            environment = _read_environment(Path(temp_dir) / "env.json")
            self.assertEqual("from-context", environment["CONSTELLATION_TEST_VALUE"])


class AutoCreateDirectoryTests(unittest.TestCase):
    def test_auto_create_dirs_cli_creates_output_without_prompt(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            dev_root = project_root / ".dev"
            output_dir = project_root / "missing" / "out"
            config_path = dev_root / "project.json"
            dev_root.mkdir()
            config_path.write_text(
                json.dumps(
                    {
                        "compiler_path": str(project_root / "fake-compiler.exe"),
                        "import_dir": [],
                        "output_dir": str(output_dir),
                    }
                ),
                encoding="utf-8",
            )

            original_cwd = os.getcwd()
            try:
                os.chdir(project_root)
                with patch("builtins.input", side_effect=AssertionError("input should not be called")):
                    build_config = resolve_config(["--config", str(config_path), "--auto-create-dirs"])
            finally:
                os.chdir(original_cwd)

            self.assertTrue(output_dir.is_dir())
            self.assertTrue(build_config.auto_create_dirs)

    def test_no_auto_create_dirs_cli_overrides_config_and_prompts(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            dev_root = project_root / ".dev"
            output_dir = project_root / "missing" / "out"
            config_path = dev_root / "project.json"
            dev_root.mkdir()
            config_path.write_text(
                json.dumps(
                    {
                        "auto_create_dirs": True,
                        "compiler_path": str(project_root / "fake-compiler.exe"),
                        "import_dir": [],
                        "output_dir": str(output_dir),
                    }
                ),
                encoding="utf-8",
            )

            original_cwd = os.getcwd()
            try:
                os.chdir(project_root)
                with patch("builtins.input", return_value="c") as input_mock:
                    build_config = resolve_config(["--config", str(config_path), "--no-auto-create-dirs"])
            finally:
                os.chdir(original_cwd)

            self.assertTrue(output_dir.is_dir())
            self.assertFalse(build_config.auto_create_dirs)
            self.assertEqual(1, input_mock.call_count)

    def test_auto_create_dirs_creates_file_extra_parent_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            source_file = temp_root / "dist" / "Plugin.dll"
            dest_file = temp_root / "deploy" / "SFSE" / "Plugins" / "Plugin.dll"
            source_file.parent.mkdir()
            source_file.write_text("dll", encoding="utf-8")

            with self.assertRaises(FileNotFoundError):
                copy_extras([{"src": str(source_file), "dest": str(dest_file)}])

            copy_extras([{"src": str(source_file), "dest": str(dest_file)}], auto_create_dirs=True)

            self.assertEqual("dll", dest_file.read_text(encoding="utf-8"))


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
            sfse_build_script = write_sfse_build_script(project_root)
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
                            str(sfse_build_script),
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


class HookContextTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.project_root = Path(self._temp.name) / "project"
        self.dev_dest = Path(self._temp.name) / "mo2" / "MyMod - Development"
        self.build_dir = self.project_root / "build"

    def resolve(self, config, argv=()):
        dev_root = self.project_root / ".dev"
        dev_root.mkdir(parents=True, exist_ok=True)
        config_path = dev_root / "project.json"
        config_path.write_text(json.dumps(config), encoding="utf-8")

        original_cwd = os.getcwd()
        try:
            os.chdir(self.project_root)
            with patch("builtins.input", side_effect=AssertionError("input should not be called")):
                return resolve_config(["--config", str(config_path), *argv])
        finally:
            os.chdir(original_cwd)

    def package_config(self):
        return {
            "auto_create_dirs": True,
            "import_dir": [],
            "build_dir": str(self.build_dir),
            "game": "skyrim",
            "package": {"name": "MyMod"},
            "deploy": {
                "dev": {"type": "folder", "dest": str(self.dev_dest)},
                "dist": {"type": "zip", "dest": "dist", "version": "1.2.3"},
            },
        }

    def test_hook_environment_for_folder_target(self):
        build_config = self.resolve(self.package_config())

        environment = constellation_main.hook_environment(build_config, "post_build")

        self.assertEqual(
            {
                "CONSTELLATION_HOOK": "post_build",
                "CONSTELLATION_PROJECT_ROOT": str(self.project_root),
                "CONSTELLATION_TARGET": "dev",
                "CONSTELLATION_TARGET_TYPE": "folder",
                "CONSTELLATION_BUILD_DIR": str(self.build_dir),
                "CONSTELLATION_PACKAGE_ROOT": str(self.build_dir / "package"),
                "CONSTELLATION_DEPLOY_DEST": str(self.dev_dest),
                "CONSTELLATION_ARCHIVE_PATH": None,
                "CONSTELLATION_PACKAGE_NAME": "MyMod",
                "CONSTELLATION_VERSION": None,
                "CONSTELLATION_GAME": "skyrim",
            },
            environment,
        )

    def test_hook_environment_for_zip_target(self):
        build_config = self.resolve(self.package_config(), argv=["--target", "dist"])

        environment = constellation_main.hook_environment(build_config, "start")

        dist_dir = self.project_root / "dist"
        self.assertEqual("start", environment["CONSTELLATION_HOOK"])
        self.assertEqual("dist", environment["CONSTELLATION_TARGET"])
        self.assertEqual("zip", environment["CONSTELLATION_TARGET_TYPE"])
        self.assertEqual(str(dist_dir), environment["CONSTELLATION_DEPLOY_DEST"])
        self.assertEqual(str(dist_dir / "MyMod-1.2.3.zip"), environment["CONSTELLATION_ARCHIVE_PATH"])
        self.assertEqual("MyMod", environment["CONSTELLATION_PACKAGE_NAME"])
        self.assertEqual("1.2.3", environment["CONSTELLATION_VERSION"])
        self.assertEqual("skyrim", environment["CONSTELLATION_GAME"])

    def test_hook_environment_for_legacy_config(self):
        output_dir = self.project_root / "out"
        build_config = self.resolve(
            {
                "auto_create_dirs": True,
                "import_dir": [],
                "build_dir": str(self.build_dir),
                "output_dir": str(output_dir),
            }
        )

        environment = constellation_main.hook_environment(build_config, "post_compile")

        self.assertEqual("post_compile", environment["CONSTELLATION_HOOK"])
        self.assertEqual(str(self.project_root), environment["CONSTELLATION_PROJECT_ROOT"])
        self.assertEqual(str(self.build_dir), environment["CONSTELLATION_BUILD_DIR"])
        self.assertEqual("starfield", environment["CONSTELLATION_GAME"])
        for name in (
            "CONSTELLATION_TARGET",
            "CONSTELLATION_TARGET_TYPE",
            "CONSTELLATION_PACKAGE_ROOT",
            "CONSTELLATION_DEPLOY_DEST",
            "CONSTELLATION_ARCHIVE_PATH",
            "CONSTELLATION_PACKAGE_NAME",
            "CONSTELLATION_VERSION",
        ):
            self.assertIsNone(environment[name], name)
        self.assertEqual(set(constellation_main.HOOK_CONTEXT_NAMES.values()), set(environment))

    def test_main_passes_build_context_to_hooks(self):
        source_root = self.project_root / "src" / "papyrus"
        source_root.mkdir(parents=True)
        (source_root / "TestQuestScript.psc").write_text(
            "ScriptName TestQuestScript Extends Quest\n",
            encoding="utf-8",
        )
        compiler_path = self.project_root / "fake-compiler.exe"
        compiler_path.write_text("fake compiler", encoding="utf-8")
        config = self.package_config()
        config.update(
            {
                "folder": "src/papyrus",
                "compiler_path": str(compiler_path),
                "commands": {
                    "start": _dump_environment_command("start-env.json"),
                    "post_build": _dump_environment_command("post-build-env.json"),
                },
            }
        )
        dev_root = self.project_root / ".dev"
        dev_root.mkdir(parents=True)
        config_path = dev_root / "project.json"
        config_path.write_text(json.dumps(config), encoding="utf-8")

        def fake_compile_build_items(build_items, *unused_args, on_success=None, **unused_kwargs):
            del unused_args, unused_kwargs
            for item in build_items:
                if on_success:
                    on_success(item)
            return []

        original_cwd = os.getcwd()
        try:
            os.chdir(self.project_root)
            with patch.dict(os.environ, {"CONSTELLATION_VERSION": "inherited"}):
                with patch.object(constellation_main, "compile_build_items", side_effect=fake_compile_build_items):
                    constellation_main.main(["--config", str(config_path)])
        finally:
            os.chdir(original_cwd)

        start_environment = _read_environment(self.project_root / "start-env.json")
        post_build_environment = _read_environment(self.project_root / "post-build-env.json")
        self.assertEqual("start", start_environment["CONSTELLATION_HOOK"])
        self.assertEqual("post_build", post_build_environment["CONSTELLATION_HOOK"])
        for environment in (start_environment, post_build_environment):
            self.assertEqual("dev", environment["CONSTELLATION_TARGET"])
            self.assertEqual(str(self.dev_dest), environment["CONSTELLATION_DEPLOY_DEST"])
            self.assertEqual(str(self.build_dir / "package"), environment["CONSTELLATION_PACKAGE_ROOT"])
            self.assertNotIn("CONSTELLATION_VERSION", environment)
            self.assertNotIn("CONSTELLATION_ARCHIVE_PATH", environment)


def _python_event_command(event_name):
    return [sys.executable, "-c", f"from pathlib import Path; Path('events.log').open('a', encoding='utf-8').write('{event_name}\\n')"]


def _dump_environment_command(file_name):
    return [sys.executable, "-c", f"import json, os; json.dump(dict(os.environ), open('{file_name}', 'w', encoding='utf-8'))"]


def _read_environment(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _append_event(project_root, event_name):
    with (project_root / "events.log").open("a", encoding="utf-8") as event_file:
        event_file.write(f"{event_name}\n")


if __name__ == "__main__":
    unittest.main()
