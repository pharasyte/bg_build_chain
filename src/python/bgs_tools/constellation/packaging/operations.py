import os
import shutil

from bgs_tools.constellation.packaging.errors import PackagingError


def recursive_copy(src, dest, auto_create_dirs=False):
    if os.path.isdir(src):
        shutil.copytree(src, dest, dirs_exist_ok=True)
    else:
        if auto_create_dirs:
            parent_dir = os.path.dirname(dest)
            if parent_dir:
                os.makedirs(parent_dir, exist_ok=True)
        shutil.copy(src, dest)


def mirror_source(source_path, copy_source_to=None, base_path=None, verbose=False):
    if not copy_source_to:
        return None

    destination = copy_source_to
    if base_path:
        relative_path = os.path.relpath(source_path, base_path)
        if verbose:
            print(f"Using directory structure at {copy_source_to} (Base Path: {base_path}, Relative Path: {relative_path})")
        destination = os.path.join(copy_source_to, relative_path)
        os.makedirs(os.path.dirname(destination), exist_ok=True)

    if verbose:
        print(f"Copying {source_path} to {destination}")
    shutil.copy(source_path, destination)
    return destination


def copy_extras(extras, auto_create_dirs=False):
    for extra in extras:
        extra_src = extra.get("src")
        extra_dest = extra.get("dest")
        remove_dest = extra.get("remove_dest", False)
        if extra_src and extra_dest:
            print(f"Copying extra from {extra_src} to {extra_dest}")
            if remove_dest and os.path.exists(extra_dest):
                print(f"Removing existing destination {extra_dest}")
                if os.path.isdir(extra_dest):
                    shutil.rmtree(extra_dest)
                else:
                    os.remove(extra_dest)

            recursive_copy(extra_src, extra_dest, auto_create_dirs=auto_create_dirs)


def resolve_package_dest(package_root, dest):
    if os.path.isabs(dest):
        raise PackagingError(f"Package extra dest {dest!r} must be relative to the package root.")

    package_root = os.path.abspath(package_root)
    dest_path = os.path.normpath(os.path.join(package_root, dest))
    if dest_path != package_root and not dest_path.startswith(package_root + os.sep):
        raise PackagingError(f"Package extra dest {dest!r} escapes the package root.")
    return dest_path


def assemble_extras(extras, package_root, project_root):
    for extra in extras:
        src = extra["src"]
        dest_path = resolve_package_dest(package_root, extra["dest"])
        src_path = src if os.path.isabs(src) else os.path.join(project_root, src)
        if not os.path.exists(src_path):
            raise PackagingError(f"Package extra src {src_path} does not exist.")

        print(f"Packaging extra {src_path} -> {dest_path}")
        recursive_copy(src_path, dest_path, auto_create_dirs=True)


def assemble_plugins(assets, package_root, verbose=False):
    for asset_path in assets:
        if not os.path.exists(asset_path):
            raise PackagingError(f"Dist packaging requires plugin asset {asset_path}, which does not exist.")

        extension = os.path.splitext(asset_path)[1].lower()
        if extension == ".esp":
            dest_dir = os.path.join(package_root, "optional")
        else:
            dest_dir = package_root
            if extension != ".esm" and verbose:
                print(f"Asset {asset_path} is neither .esm nor .esp; placing at the package root.")

        os.makedirs(dest_dir, exist_ok=True)
        print(f"Packaging plugin {asset_path} -> {dest_dir}")
        shutil.copy(asset_path, dest_dir)


def copy_assets(assets, assets_dir):
    for asset_path in assets:
        if os.path.exists(asset_path):
            if not os.path.exists(assets_dir):
                os.makedirs(assets_dir, exist_ok=True)
            print(f"Copying {asset_path} to {assets_dir}")
            shutil.copy(asset_path, assets_dir)
        else:
            print(f"Asset {asset_path} does not exist. Skipping.")
