import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from bgs_tools.constellation.resources import write_sfse_build_script


def _powershell():
    return shutil.which("pwsh") or shutil.which("powershell")


@unittest.skipUnless(_powershell(), "PowerShell is not available")
class SfseBuildScriptTests(unittest.TestCase):
    def test_stages_sfse_tree_without_native_build_target(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            source_file = project_root / "SFSE" / "Plugins" / "Example" / "config.txt"
            staged_file = project_root / "dist" / "SFSE" / "Plugins" / "Example" / "config.txt"
            source_file.parent.mkdir(parents=True)
            source_file.write_text("generic", encoding="utf-8")
            script_path = write_sfse_build_script(project_root)

            completed = subprocess.run(
                [
                    _powershell(),
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script_path),
                    "-ProjectRoot",
                    str(project_root),
                    "-Clean",
                    "-RequireArtifacts",
                ],
                check=False,
                capture_output=True,
                text=True,
            )

            self.assertEqual(0, completed.returncode, completed.stderr + completed.stdout)
            self.assertEqual("generic", staged_file.read_text(encoding="utf-8"))

    def test_write_sfse_build_script_refuses_to_overwrite_by_default(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            script_path = write_sfse_build_script(project_root)

            with self.assertRaises(FileExistsError):
                write_sfse_build_script(project_root)

            self.assertEqual(script_path, write_sfse_build_script(project_root, overwrite=True))


if __name__ == "__main__":
    unittest.main()
