import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parents[1]
BGS_TOOLS_DIR = PACKAGE_DIR.parent
LEGACY_BUILD_DIR = BGS_TOOLS_DIR / "build"

DEFAULT_CONFIG = ".\\.dev\\project.json"
DEFAULT_SRCDIR = "src\\papyrus"
DEFAULT_IMPORT = ["F:\\SteamLibrary\\steamapps\\common\\Starfield\\Data\\Scripts\\Source\\Base"]
DEFAULT_OUTPUT = "F:\\Mod Files\\Starfield\\MO2\\overwrite\\scripts"
DEFAULT_CAPRICA = "F:\\SteamLibrary\\steamapps\\common\\Starfield\\Data\\scripts\\Source\\User"
DEFAULT_GAME = "starfield"

# Papyrus flags file per game, keyed by the name a project.json "game" field
# carries. The key is also Caprica's --game argument for that game.
GAME_FLAGS = {
    "starfield": "Starfield_Papyrus_Flags.flg",
    "skyrim": "TESV_Papyrus_Flags.flg",
}

CONFIG_DEFAULTS = {
    "compiler_path": os.path.join(str(LEGACY_BUILD_DIR), "caprica.exe"),
}

RED = "\033[1;31m"
GREEN = "\033[1;32m"
RESET = "\033[0;0m"

