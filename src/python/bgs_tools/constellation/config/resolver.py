import json
import os
from dataclasses import dataclass

from bgs_tools.constellation.commands import CommandConfigError, normalize_commands
from bgs_tools.constellation.config.arguments import build_parser
from bgs_tools.constellation.config.constants import (
    CONFIG_DEFAULTS,
    DEFAULT_GAME,
    DEFAULT_IMPORT,
    DEFAULT_OUTPUT,
    DEFAULT_SRCDIR,
    GAME_FLAGS,
)

BOOLEAN_OPTIONAL_ARGS = {"auto_create_dirs"}

DEPLOY_TYPES = ("folder", "zip")
DEPLOY_MODES = ("merge", "mirror")
PACKAGE_IGNORED_KEYS = {
    "output_dir": "the package tree owns that location",
    "copy_source_to": "the package tree owns that location",
    "extras": "use 'package.extras' instead",
    "assets_dir": "package mode never writes plugins back to the repository",
}


@dataclass
class BuildConfig:
    args: object
    values: dict
    project_root: str
    verbose: bool
    project_namespace: str | None
    preprocessor_imports: list[str]
    import_dir: list[str]
    output_dir: str
    copy_source_to: str | None
    assets_dir: str | None
    assets: list[str]
    extras: list[dict]
    commands: dict[str, list]
    compiler_path: str
    game: str
    build_dir: str
    auto_create_dirs: bool
    package_mode: bool = False
    package_name: str | None = None
    package_extras: list[dict] | None = None
    deploy_targets: dict[str, dict] | None = None
    target: str | None = None

    @property
    def package_root(self):
        return os.path.join(self.build_dir, "package") if self.package_mode else None

    @property
    def deploy_target(self):
        if not self.package_mode:
            return None
        return self.deploy_targets[self.target]


def load_config(config_name):
    if not os.path.exists(config_name):
        return None

    with open(config_name, "r", encoding="utf-8") as config_file:
        return json.load(config_file)


def save_config(config_path, config):
    with open(config_path, "w", encoding="utf-8") as config_file:
        json.dump(config, config_file, indent=4)


def merge_config(args, config=None):
    merged_config = {} if config is None else dict(config)
    arg_options = [value for value in args.__dir__() if not value.startswith("_")]

    for arg_name in arg_options:
        arg_value = getattr(args, arg_name)
        if arg_name in BOOLEAN_OPTIONAL_ARGS:
            if arg_value is not None:
                merged_config[arg_name] = arg_value
        elif arg_value:
            merged_config[arg_name] = arg_value

    return merged_config


def verify_or_create_directory(name, directory, auto_create=False):
    if not os.path.exists(directory):
        if auto_create:
            print(f"Creating directory {directory}")
            os.makedirs(directory, exist_ok=True)
            return directory

        dir_exists = False
        while not dir_exists:
            answer = input(f"Directory {directory} does not exist. (c)reate/(m)odify/(e)xit? ")
            if answer == "e":
                raise SystemExit()
            if answer == "c":
                print(f"Creating directory {directory}")
                os.makedirs(directory)
                dir_exists = True
            elif answer == "m":
                directory = input(f"Enter {name} directory: ")
            else:
                raise ValueError(f"Invalid answer {answer}")

    return directory


def resolve_project_import_root(project_dir, project_config):
    # Prefer the dependency's dev deploy destination: it holds post-preprocess
    # source for files that actually compiled, and persists between builds
    # (unlike the package tree under build_dir).
    deploy = project_config.get("deploy")
    dev_target = deploy.get("dev") if isinstance(deploy, dict) else None
    if isinstance(dev_target, dict) and dev_target.get("type") == "folder" and dev_target.get("dest"):
        dest = dev_target["dest"]
        if not os.path.isabs(dest):
            dest = os.path.join(project_dir, dest)
        deployed_source = os.path.normpath(os.path.join(dest, "Scripts", "Source"))
        if os.path.isdir(deployed_source):
            print(f"Import {project_dir}: using dev deploy source {deployed_source}")
            return deployed_source

    # Legacy fallback for dependencies that haven't migrated to package mode.
    copy_source_to = project_config.get("copy_source_to")
    if copy_source_to and os.path.isdir(copy_source_to):
        print(f"Import {project_dir}: using copy_source_to mirror {copy_source_to}")
        return os.path.normpath(copy_source_to)

    # Raw authored source: the project.json "folder" (default src/papyrus),
    # mirroring how the main build resolves --folder.
    src_dir = os.path.normpath(os.path.join(project_dir, project_config.get("folder", DEFAULT_SRCDIR)))
    print(f"Import {project_dir}: using raw source {src_dir}")
    return src_dir


def get_project_imports(project_dir, loaded_projects=None):
    if loaded_projects is None:
        loaded_projects = [os.getcwd()]

    print(f"Getting imports for {project_dir}")

    project_config_path = os.path.join(project_dir, ".dev", "project.json")
    if not os.path.isfile(project_config_path):
        print(
            f"Imported project {project_dir} has no .dev\\project.json. "
            "Check the 'import_projects' entry: the path may be stale or the project may not have a constellation config."
        )
        raise SystemExit(1)

    with open(project_config_path, "r", encoding="utf-8") as config_file:
        project_config = json.load(config_file)

    imports = [resolve_project_import_root(project_dir, project_config)]
    print(f"Imports: {imports}")

    imports = list(set(imports + project_config.get("import_dir", [])))
    import_projects = project_config.get("import_projects", [])
    if import_projects:
        for project in import_projects:
            if isinstance(project, dict):
                project = project["path"]
            if project in loaded_projects:
                print(f"Project {project} already loaded. Skipping.")
                continue

            loaded_projects.append(project)
            imports = list(set(imports + get_project_imports(project, loaded_projects)))

    return imports


def coerce_preprocessor_imports(config):
    preprocessor_imports = config.get("preprocessor_imports", [])

    if isinstance(preprocessor_imports, str):
        return [preprocessor_imports]
    if not isinstance(preprocessor_imports, list):
        print("Preprocessor imports must be a list of directories.")
        raise SystemExit(1)

    return preprocessor_imports


def resolve_import_dirs(config):
    import_dir = config.get("import_dir", DEFAULT_IMPORT)
    if not isinstance(import_dir, list):
        import_dir = [import_dir]

    import_projects = config.get("import_projects", [])
    print(f"Import projects: {import_projects}")

    for project in import_projects:
        if isinstance(project, dict):
            project = project["path"]
        import_dir = list(set(import_dir + get_project_imports(project)))

    print(f"Importing from {import_dir}")
    return import_dir


def normalize_deploy_targets(deploy):
    if not isinstance(deploy, dict) or not deploy:
        print("'deploy' must be a non-empty object mapping target names to target configs.")
        raise SystemExit(1)

    targets = {}
    for name, target in deploy.items():
        if not isinstance(target, dict):
            print(f"Deploy target '{name}' must be an object.")
            raise SystemExit(1)

        target = dict(target)
        target_type = target.get("type")
        if target_type not in DEPLOY_TYPES:
            print(f"Deploy target '{name}' has invalid type {target_type!r} (expected one of: {', '.join(DEPLOY_TYPES)}).")
            raise SystemExit(1)
        if not target.get("dest"):
            print(f"Deploy target '{name}' requires a 'dest'.")
            raise SystemExit(1)

        if target_type == "folder":
            mode = target.setdefault("mode", "merge")
            if mode not in DEPLOY_MODES:
                print(f"Deploy target '{name}' has invalid mode {mode!r} (expected one of: {', '.join(DEPLOY_MODES)}).")
                raise SystemExit(1)
        elif "mode" in target:
            print(f"Deploy target '{name}': 'mode' only applies to folder targets.")
            raise SystemExit(1)
        elif not target.get("version"):
            print(f"Deploy target '{name}' requires a 'version' for the archive name.")
            raise SystemExit(1)

        targets[name] = target
    return targets


def normalize_package_extras(extras):
    if not isinstance(extras, list):
        print("'package.extras' must be a list of {src, dest} objects.")
        raise SystemExit(1)

    for extra in extras:
        if not isinstance(extra, dict) or not extra.get("src") or not extra.get("dest"):
            print(f"Package extra {extra!r} must be an object with 'src' and 'dest'.")
            raise SystemExit(1)
        if "remove_dest" in extra:
            print("Package extras do not support 'remove_dest': package destinations are always fresh.")
            raise SystemExit(1)
    return extras


def select_deploy_target(deploy_targets, config):
    target = config.get("target") or "dev"
    if target not in deploy_targets:
        available = ", ".join(sorted(deploy_targets))
        print(f"Deploy target '{target}' is not defined in the 'deploy' section (available: {available}).")
        raise SystemExit(1)

    deploy_mode = config.get("deploy_mode")
    if deploy_mode:
        if deploy_targets[target].get("type") != "folder":
            print(f"--deploy-mode only applies to folder deploy targets; '{target}' is a {deploy_targets[target]['type']} target.")
            raise SystemExit(1)
        deploy_targets[target]["mode"] = deploy_mode
    return target


# Name the game being built, refusing a name with no entry in GAME_FLAGS.
def resolve_game(config):
    game = config.get("game", DEFAULT_GAME)
    if not isinstance(game, str) or game not in GAME_FLAGS:
        available = ", ".join(sorted(GAME_FLAGS))
        print(f"Unknown game {game!r} (available: {available}).")
        raise SystemExit(1)
    return game


def resolve_config(argv=None):
    project_root = os.path.abspath(os.getcwd())
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.config:
        config = load_config(args.config)
        if not config and not args.save_config:
            print(f"Config {args.config} does not exist. Use --save-config to create it.")
            raise SystemExit()
    else:
        config = {}

    config = merge_config(args, config)

    if args.save_config:
        save_config(args.config, config)

    verbose = bool(config.get("verbose", args.verbose))
    if verbose:
        pretty_config = json.dumps(config, indent=4)
        print(f"Using config:\n{pretty_config}")

    game = resolve_game(config)
    build_dir = os.path.abspath(args.build_dir if args.build_dir else config.get("build_dir", "build"))
    auto_create_dirs = bool(config.get("auto_create_dirs", False))

    deploy = config.get("deploy")
    package_mode = deploy is not None
    if not package_mode and (config.get("target") or config.get("deploy_mode")):
        print("--target/--deploy-mode require a 'deploy' section in the project config (package mode).")
        raise SystemExit(1)

    package_name = None
    package_extras = []
    deploy_targets = None
    target = None

    if package_mode:
        deploy_targets = normalize_deploy_targets(deploy)
        target = select_deploy_target(deploy_targets, config)

        package = config.get("package") or {}
        package_name = package.get("name") or os.path.basename(project_root)
        package_extras = normalize_package_extras(package.get("extras", []))

        for ignored_key, reason in PACKAGE_IGNORED_KEYS.items():
            if config.get(ignored_key):
                print(f"Warning: '{ignored_key}' is ignored in package mode; {reason}.")

        # The package tree owns compile output and mirrored source.
        output_dir = os.path.join(build_dir, "package", "Scripts")
        copy_source_to = os.path.join(output_dir, "Source")
        extras = []

        for target_config in deploy_targets.values():
            if not os.path.isabs(target_config["dest"]):
                target_config["dest"] = os.path.join(project_root, target_config["dest"])

        selected = deploy_targets[target]
        if selected["type"] == "folder":
            selected["dest"] = verify_or_create_directory("deploy", selected["dest"], auto_create=auto_create_dirs)
    else:
        # DEFAULT_OUTPUT is a Starfield Mod Organizer path.
        if "output_dir" not in config and game != DEFAULT_GAME:
            print(f"Game {game!r} has no default output directory; set 'output_dir' or a 'deploy' section.")
            raise SystemExit(1)
        output_dir = verify_or_create_directory("output", config.get("output_dir", DEFAULT_OUTPUT), auto_create=auto_create_dirs)
        copy_source_to = config.get("copy_source_to")
        extras = config.get("extras", [])

    try:
        commands = normalize_commands(config.get("commands", {}))
    except CommandConfigError as exc:
        print(exc)
        raise SystemExit(1) from exc

    return BuildConfig(
        args=args,
        values=config,
        project_root=project_root,
        verbose=verbose,
        project_namespace=config.get("project_namespace"),
        preprocessor_imports=coerce_preprocessor_imports(config),
        import_dir=resolve_import_dirs(config),
        output_dir=output_dir,
        copy_source_to=copy_source_to,
        assets_dir=config.get("assets_dir"),
        assets=config.get("assets", []),
        extras=extras,
        commands=commands,
        compiler_path=config.get("compiler_path", CONFIG_DEFAULTS["compiler_path"]),
        game=game,
        build_dir=build_dir,
        auto_create_dirs=auto_create_dirs,
        package_mode=package_mode,
        package_extras=package_extras,
        package_name=package_name,
        deploy_targets=deploy_targets,
        target=target,
    )
