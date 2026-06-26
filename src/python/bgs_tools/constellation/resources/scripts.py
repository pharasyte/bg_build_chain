from importlib import resources
from pathlib import Path


RESOURCE_PACKAGE = "bgs_tools.constellation.resources"
SFSE_BUILD_SCRIPT_NAME = "build-sfse.ps1"


def write_sfse_build_script(project_root, relative_path="scripts/build-sfse.ps1", overwrite=False):
    project_root = Path(project_root)
    target_path = project_root / relative_path

    if target_path.exists() and not overwrite:
        raise FileExistsError(f"Refusing to overwrite existing file: {target_path}")

    target_path.parent.mkdir(parents=True, exist_ok=True)
    script_text = resources.files(RESOURCE_PACKAGE).joinpath(SFSE_BUILD_SCRIPT_NAME).read_text(encoding="utf-8")
    target_path.write_text(script_text, encoding="utf-8", newline="\n")
    return target_path
