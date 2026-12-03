import contextlib
import io
import unittest
from unittest.mock import MagicMock, patch

from bgs_tools.constellation.compile.compiler import compile_script

CK_COMPILER = "F:\\SteamLibrary\\steamapps\\common\\Starfield\\Papyrus Compiler\\PapyrusCompiler.exe"
SKYRIM_CK_COMPILER = "F:\\SteamLibrary\\steamapps\\common\\Skyrim Special Edition\\Papyrus Compiler\\PapyrusCompiler.exe"
CAPRICA = "F:\\Tools\\Caprica\\Caprica.exe"


class CompileCommandTests(unittest.TestCase):
    def command_for(self, executable, game, import_dir="C:\\imports"):
        process = MagicMock()
        process.stdout.readline.return_value = ""
        process.stderr.readline.return_value = ""
        process.wait.return_value = 0
        with patch("bgs_tools.constellation.compile.compiler.subprocess.Popen", return_value=process) as popen:
            with contextlib.redirect_stdout(io.StringIO()):
                compile_script("Script.psc", import_dir, "C:\\out", executable, game)
        return popen.call_args.args[0]

    def test_starfield_command_matches_pre_change_literal(self):
        cmd = self.command_for(CK_COMPILER, "starfield")
        self.assertEqual(cmd, [CK_COMPILER, "Script.psc", "-f=Starfield_Papyrus_Flags.flg", "-i=C:\\imports", "-o=C:\\out"])

    def test_skyrim_command_uses_tesv_flags(self):
        cmd = self.command_for(SKYRIM_CK_COMPILER, "skyrim")
        self.assertEqual(cmd, [SKYRIM_CK_COMPILER, "Script.psc", "-f=TESV_Papyrus_Flags.flg", "-i=C:\\imports", "-o=C:\\out"])

    def test_caprica_inserts_starfield_game(self):
        cmd = self.command_for(CAPRICA, "starfield")
        self.assertEqual(cmd, [CAPRICA, "--game", "starfield", "Script.psc", "-f=Starfield_Papyrus_Flags.flg", "-i=C:\\imports", "-o=C:\\out"])

    def test_caprica_inserts_skyrim_game(self):
        cmd = self.command_for(CAPRICA, "skyrim")
        self.assertEqual(cmd, [CAPRICA, "--game", "skyrim", "Script.psc", "-f=TESV_Papyrus_Flags.flg", "-i=C:\\imports", "-o=C:\\out"])

    def test_import_dir_list_is_joined_with_semicolons(self):
        cmd = self.command_for(CK_COMPILER, "starfield", import_dir=["C:\\a", "C:\\b"])
        self.assertEqual(cmd[3], "-i=C:\\a;C:\\b")


if __name__ == "__main__":
    unittest.main()
