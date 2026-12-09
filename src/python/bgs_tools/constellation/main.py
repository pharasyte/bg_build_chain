import os
import sys

from bgs_tools.constellation.compile import (
    BGBCompileError,
    collect_script_files,
    compile_build_items,
    filter_script_files,
    prepare_build_dir,
    stage_source_file_at,
    stage_source_files,
)
from bgs_tools.constellation.commands import CommandHookError, run_commands
from bgs_tools.constellation.config import resolve_config
from bgs_tools.constellation.config.constants import DEFAULT_SRCDIR, GREEN, RESET
from bgs_tools.constellation.packaging import (
    PackagingError,
    archive_path,
    assemble_extras,
    assemble_plugins,
    copy_assets,
    copy_extras,
    deploy_package,
    mirror_source,
)
from bgs_tools.constellation.preprocessor import PreprocessorError, preprocess_build_items, preprocess_file
from bgs_tools.constellation.preprocessor.lift import parse_script_name


def verbose_print(verbose, message):
    if verbose:
        print(message)


def option(build_config, name, default=None):
    return build_config.values.get(name, getattr(build_config.args, name, default))


def validate_compiler(compiler_path):
    print(f"Using compiler at {compiler_path}")
    if not os.path.isfile(compiler_path):
        print(f"Compiler not found at {compiler_path}.")
        raise SystemExit(1)


def is_inside(path, directory):
    path = os.path.normcase(os.path.abspath(path))
    directory = os.path.normcase(os.path.abspath(directory))
    return path.startswith(directory + os.sep)


def namespaced_relative_path(file_path):
    """Derive a stage-relative path from the file's ScriptName declaration.

    The compiler resolves a script's namespace from its path relative to the
    import root, so `ScriptName a:b:Thing` has to stage at a\\b\\Thing.psc.
    Returns None when the script is not namespaced or has no declaration.
    """
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as source_file:
            script_name = parse_script_name(source_file.read())
    except OSError:
        return None

    if not script_name or ":" not in script_name:
        return None

    parts = script_name.split(":")
    extension = os.path.splitext(file_path)[1]
    return os.path.join(*parts[:-1], parts[-1] + extension)


def stage_single_file(file_path, build_config):
    file_path = os.path.abspath(file_path)
    folder = option(build_config, "folder") or DEFAULT_SRCDIR
    source_folder = os.path.abspath(os.path.join(build_config.project_root, folder))

    # Staging from the file's own parent directory would discard the namespace
    # directories the compiler needs, so prefer the project's source folder.
    if is_inside(file_path, source_folder):
        os.chdir(source_folder)
        return stage_source_files([file_path], source_folder, build_config.build_dir)

    relative_path = namespaced_relative_path(file_path)
    if relative_path:
        os.chdir(os.path.dirname(file_path))
        return stage_source_file_at(file_path, relative_path, build_config.build_dir)

    source_root = os.path.dirname(file_path)
    os.chdir(source_root)
    return stage_source_files([file_path], source_root, build_config.build_dir)


def stage_folder(folder, build_config):
    abs_folder = os.path.abspath(folder)
    os.chdir(abs_folder)
    print(f"Abs folder: {abs_folder}")
    print(f"Filter: {option(build_config, 'filter')}")

    files = collect_script_files(abs_folder, no_recurse=bool(option(build_config, "no_recurse", False)))
    verbose_print(build_config.verbose, f"Found {len(files)} scripts:\n{files}")

    selected_files = filter_script_files(files, option(build_config, "filter"), verbose=build_config.verbose)
    return stage_source_files(selected_files, abs_folder, build_config.build_dir)


def print_collection_dry_run(build_items):
    for item in build_items:
        print(f"{item.original_path} -> {item.staged_path}")


def run_debug_preprocessor(build_config):
    print("Debugging preprocessor.")
    file_path = option(build_config, "file")
    if not file_path:
        print("Please specify a file to debug the preprocessor.")
        raise SystemExit(1)

    build_items = stage_single_file(file_path, build_config)
    results = preprocess_file(
        build_items[0].staged_path,
        build_config.output_dir,
        imports=build_config.preprocessor_imports,
        context=build_config.values,
        collect_metadata=True,
    )
    print(results)
    raise SystemExit(0)


def compile_items(build_items, build_config):
    staged_import_dir = os.path.join(build_config.build_dir, "src")
    import_dir = [staged_import_dir] + list(build_config.import_dir)
    successful_items = []

    compile_build_items(
        build_items,
        import_dir,
        build_config.output_dir,
        build_config.compiler_path,
        build_config.game,
        verbose=build_config.verbose,
        continue_on_error=bool(option(build_config, "continue_on_error", False)),
        on_success=successful_items.append,
    )
    return successful_items


def mirror_successful_sources(build_items, build_config):
    staged_import_dir = os.path.join(build_config.build_dir, "src")
    for item in build_items:
        stage_root = item.stage_root or staged_import_dir
        mirror_source(
            item.staged_path,
            copy_source_to=build_config.copy_source_to,
            base_path=stage_root,
            verbose=build_config.verbose,
        )


# Every variable Constellation owns in a hook's environment, keyed by value.
HOOK_CONTEXT_NAMES = {
    "hook": "CONSTELLATION_HOOK",
    "project_root": "CONSTELLATION_PROJECT_ROOT",
    "target": "CONSTELLATION_TARGET",
    "target_type": "CONSTELLATION_TARGET_TYPE",
    "build_dir": "CONSTELLATION_BUILD_DIR",
    "package_root": "CONSTELLATION_PACKAGE_ROOT",
    "deploy_dest": "CONSTELLATION_DEPLOY_DEST",
    "archive_path": "CONSTELLATION_ARCHIVE_PATH",
    "package_name": "CONSTELLATION_PACKAGE_NAME",
    "version": "CONSTELLATION_VERSION",
    "game": "CONSTELLATION_GAME",
}


# Build-context variables for one hook run: a str sets the variable, None removes it.
def hook_environment(build_config, hook_name):
    values = dict.fromkeys(HOOK_CONTEXT_NAMES)
    values.update(
        hook=hook_name,
        project_root=build_config.project_root,
        build_dir=build_config.build_dir,
        game=build_config.game,
    )
    if build_config.package_mode:
        target = build_config.deploy_target
        values.update(
            target=build_config.target,
            target_type=target["type"],
            package_root=build_config.package_root,
            deploy_dest=target["dest"],
            package_name=build_config.package_name,
        )
        if target["type"] == "zip":
            version = str(target["version"])
            values.update(
                version=version,
                archive_path=archive_path(target["dest"], build_config.package_name, version),
            )
    return {HOOK_CONTEXT_NAMES[key]: value for key, value in values.items()}


def run_lifecycle_commands(build_config, hook_name):
    run_commands(
        build_config.commands,
        hook_name,
        build_config.project_root,
        context=hook_environment(build_config, hook_name),
        verbose=build_config.verbose,
    )


def package_and_deploy(build_config):
    assemble_extras(build_config.package_extras, build_config.package_root, build_config.project_root)
    # Plugins are only ever read, never written: the CK owns them in place in the
    # MO2 folder, and repository copies are maintained by hand. Folder (dev)
    # deploys leave them alone entirely; archive deploys ship a copy.
    if build_config.deploy_target["type"] == "zip":
        assemble_plugins(build_config.assets, build_config.package_root, verbose=build_config.verbose)
    deploy_package(
        build_config.package_root,
        build_config.deploy_target,
        build_config.package_name,
        verbose=build_config.verbose,
    )


def main(argv=None):
    build_config = resolve_config(argv)
    dry_run_level = option(build_config, "dry_run_level")
    hooks_enabled = not dry_run_level and not option(build_config, "debug_preprocessor", False)

    try:
        if hooks_enabled:
            run_lifecycle_commands(build_config, "start")
    except CommandHookError as exc:
        print(exc)
        raise SystemExit(1) from exc

    prepare_build_dir(build_config.build_dir)
    if build_config.package_mode:
        # In package mode output_dir points inside the freshly wiped build dir;
        # the compiler expects it to exist.
        os.makedirs(build_config.output_dir, exist_ok=True)
    print(f"{GREEN}Build directory: {build_config.build_dir}{RESET}")
    validate_compiler(build_config.compiler_path)

    print(f"args: {build_config.args}")

    if option(build_config, "debug_preprocessor", False):
        run_debug_preprocessor(build_config)

    if option(build_config, "file"):
        build_items = stage_single_file(option(build_config, "file"), build_config)
    else:
        # folder precedence: CLI --folder > project.json "folder" > DEFAULT_SRCDIR.
        # (--folder now defaults to None so a project.json key is no longer clobbered.)
        folder = option(build_config, "folder") or DEFAULT_SRCDIR
        build_items = stage_folder(folder, build_config)

    if dry_run_level == "collectFiles":
        print_collection_dry_run(build_items)
        return

    try:
        if not option(build_config, "disable_preprocessor", False):
            results = preprocess_build_items(
                build_items,
                enabled=True,
                imports=build_config.preprocessor_imports,
                context=build_config.values,
                collect_metadata=(dry_run_level == "preprocess"),
            )
            if dry_run_level == "preprocess":
                print(results)
                return

        if hooks_enabled:
            run_lifecycle_commands(build_config, "post_preprocess")

        successful_items = compile_items(build_items, build_config)

        if hooks_enabled:
            run_lifecycle_commands(build_config, "post_compile")

        mirror_successful_sources(successful_items, build_config)
    except PreprocessorError as exc:
        print(exc)
        raise SystemExit(1) from exc
    except BGBCompileError as exc:
        raise SystemExit(1) from exc
    except CommandHookError as exc:
        print(exc)
        raise SystemExit(1) from exc

    if build_config.package_mode:
        try:
            package_and_deploy(build_config)
        except PackagingError as exc:
            print(exc)
            raise SystemExit(1) from exc
    else:
        copy_extras(build_config.extras, auto_create_dirs=build_config.auto_create_dirs)
        copy_assets(build_config.assets, build_config.assets_dir)

    try:
        if hooks_enabled:
            run_lifecycle_commands(build_config, "post_build")
    except CommandHookError as exc:
        print(exc)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main(sys.argv[1:])
