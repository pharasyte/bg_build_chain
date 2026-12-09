import os
import subprocess
from dataclasses import dataclass
from collections.abc import Mapping


SUPPORTED_HOOKS = ("start", "post_preprocess", "post_compile", "post_build")

HOOK_ALIASES = {
    "pre_preprocess": "start",
    "post_preprocess_pre_compile": "post_preprocess",
    "pre_compile": "post_preprocess",
    "post_compile_pre_build": "post_compile",
    "pre_build": "post_compile",
}

COMMAND_OBJECT_KEYS = {"command", "cwd", "env", "shell", "name"}


class CommandConfigError(ValueError):
    pass


class CommandHookError(RuntimeError):
    pass


@dataclass(frozen=True)
class CommandSpec:
    command: str | list[str]
    cwd: str | None = None
    env: dict[str, str] | None = None
    shell: bool | None = None
    name: str | None = None


def normalize_commands(commands_config):
    hooks = {hook: [] for hook in SUPPORTED_HOOKS}
    if not commands_config:
        return hooks

    if not isinstance(commands_config, Mapping):
        raise CommandConfigError("commands must be an object keyed by lifecycle hook name.")

    for raw_hook_name, raw_hook_commands in commands_config.items():
        hook_name = HOOK_ALIASES.get(raw_hook_name, raw_hook_name)
        if hook_name not in hooks:
            supported_names = ", ".join(SUPPORTED_HOOKS)
            alias_names = ", ".join(HOOK_ALIASES)
            raise CommandConfigError(
                f"Unknown command hook '{raw_hook_name}'. Supported hooks: {supported_names}. Aliases: {alias_names}."
            )

        hooks[hook_name].extend(_normalize_hook_commands(raw_hook_commands, raw_hook_name))

    return hooks


# Run every command registered for hook_name; context names variables to set
# (str) or remove (None) in each command's child environment.
def run_commands(commands, hook_name, project_root, context=None, verbose=False):
    if hook_name not in SUPPORTED_HOOKS:
        raise CommandHookError(f"Unknown lifecycle hook '{hook_name}'.")

    for command in commands.get(hook_name, []):
        _run_command(command, hook_name, project_root, context=context, verbose=verbose)


def _normalize_hook_commands(raw_hook_commands, hook_name):
    if raw_hook_commands is None:
        return []

    if isinstance(raw_hook_commands, str) or isinstance(raw_hook_commands, Mapping) or _is_argv_command(raw_hook_commands):
        return [_coerce_command(raw_hook_commands, hook_name)]

    if isinstance(raw_hook_commands, list):
        return [_coerce_command(command, hook_name) for command in raw_hook_commands]

    raise CommandConfigError(f"commands.{hook_name} must be a string, argv list, object, or list of commands.")


def _coerce_command(raw_command, hook_name):
    if isinstance(raw_command, str):
        return CommandSpec(command=raw_command)

    if _is_argv_command(raw_command):
        return CommandSpec(command=list(raw_command))

    if isinstance(raw_command, Mapping):
        unknown_keys = set(raw_command) - COMMAND_OBJECT_KEYS
        if unknown_keys:
            keys = ", ".join(sorted(unknown_keys))
            raise CommandConfigError(f"commands.{hook_name} contains unsupported command keys: {keys}.")

        if "command" not in raw_command:
            raise CommandConfigError(f"commands.{hook_name} command objects must include a command field.")

        command = raw_command["command"]
        if isinstance(command, str):
            coerced_command = command
        elif _is_argv_command(command):
            coerced_command = list(command)
        else:
            raise CommandConfigError(f"commands.{hook_name}.command must be a string or argv list.")

        cwd = raw_command.get("cwd")
        if cwd is not None and not isinstance(cwd, str):
            raise CommandConfigError(f"commands.{hook_name}.cwd must be a string.")

        env = raw_command.get("env")
        if env is not None:
            if not isinstance(env, Mapping):
                raise CommandConfigError(f"commands.{hook_name}.env must be an object.")
            env = {str(key): str(value) for key, value in env.items()}

        shell = raw_command.get("shell")
        if shell is not None and not isinstance(shell, bool):
            raise CommandConfigError(f"commands.{hook_name}.shell must be true or false.")

        name = raw_command.get("name")
        if name is not None and not isinstance(name, str):
            raise CommandConfigError(f"commands.{hook_name}.name must be a string.")

        return CommandSpec(command=coerced_command, cwd=cwd, env=env, shell=shell, name=name)

    raise CommandConfigError(f"commands.{hook_name} contains an invalid command entry.")


def _is_argv_command(value):
    return isinstance(value, list) and all(isinstance(part, str) for part in value)


def _run_command(command, hook_name, project_root, context=None, verbose=False):
    cwd = _resolve_cwd(command.cwd, project_root)
    env = os.environ.copy()
    if command.env:
        env.update(command.env)
    if context:
        for name, value in context.items():
            if value is None:
                env.pop(name, None)
            else:
                env[name] = value

    shell = command.shell if command.shell is not None else isinstance(command.command, str)
    display_name = command.name or _display_command(command.command)
    print(f"Running {hook_name} command: {display_name}")
    if verbose:
        print(f"Command cwd: {cwd}")

    try:
        completed = subprocess.run(command.command, cwd=cwd, env=env, shell=shell, check=False)
    except OSError as exc:
        raise CommandHookError(f"{hook_name} command failed to start: {display_name}: {exc}") from exc

    if completed.returncode != 0:
        raise CommandHookError(f"{hook_name} command failed with exit code {completed.returncode}: {display_name}")


def _resolve_cwd(cwd, project_root):
    root = os.path.abspath(project_root)
    if cwd is None:
        return root
    if os.path.isabs(cwd):
        return cwd
    return os.path.abspath(os.path.join(root, cwd))


def _display_command(command):
    if isinstance(command, str):
        return command
    return subprocess.list2cmdline(command)