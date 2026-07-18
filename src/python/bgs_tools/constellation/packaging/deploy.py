import os
import shutil

from bgs_tools.constellation.config.constants import GREEN, RESET
from bgs_tools.constellation.packaging.errors import PackagingError
from bgs_tools.constellation.packaging.operations import recursive_copy


def deploy_folder(package_root, dest, mode="merge", verbose=False):
    os.makedirs(dest, exist_ok=True)
    for entry in sorted(os.listdir(package_root)):
        src_path = os.path.join(package_root, entry)
        dest_path = os.path.join(dest, entry)

        if mode == "mirror" and os.path.exists(dest_path):
            if verbose:
                print(f"Removing {dest_path} before mirror copy")
            if os.path.isdir(dest_path) and not os.path.islink(dest_path):
                shutil.rmtree(dest_path)
            else:
                os.remove(dest_path)

        print(f"Deploying {entry} -> {dest_path}")
        recursive_copy(src_path, dest_path, auto_create_dirs=True)

    print(f"{GREEN}Deployed package to {dest} ({mode}){RESET}")
    return dest


def deploy_zip(package_root, dest_dir, name, version):
    if not version:
        raise PackagingError("Zip deploy targets require a 'version'.")

    os.makedirs(dest_dir, exist_ok=True)
    archive_base = os.path.join(dest_dir, f"{name}-{version}")
    archive_path = shutil.make_archive(archive_base, "zip", root_dir=package_root)
    print(f"{GREEN}Created archive {archive_path}{RESET}")
    return archive_path


def deploy_package(package_root, target, package_name, verbose=False):
    target_type = target["type"]
    if target_type == "folder":
        return deploy_folder(package_root, target["dest"], mode=target.get("mode", "merge"), verbose=verbose)
    if target_type == "zip":
        return deploy_zip(package_root, target["dest"], package_name, target.get("version"))
    raise PackagingError(f"Unknown deploy target type {target_type!r}.")
