import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "build-sfse.ps1"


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

            completed = subprocess.run(
                [
                    _powershell(),
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(SCRIPT_PATH),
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


if __name__ == "__main__":
    unittest.main()
