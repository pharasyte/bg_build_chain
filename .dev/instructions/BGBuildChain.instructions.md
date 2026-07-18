# bgBuildChain Copilot Instructions

## Top-Level Instructions

- Every time you make changes in this project, re-read this file and decide whether it also needs to be updated. If the architecture, workflow, module boundaries, config format, or known limitations change, update this file in the same piece of work.
- Treat `bgBuildChain/` as the repository root when working here. Paths in these instructions are relative to that root.
- Prefer source-grounded changes over assumptions. The README currently does not describe this project accurately, so use the Python source as the primary reference.
- Keep changes small and local. This codebase has partially duplicated logic and unfinished subsystems, so broad refactors are high risk unless explicitly requested.
- Preserve current behavior unless the task is specifically to change behavior. In particular, be careful around build orchestration, import resolution, file copying, and git side effects.

## Project Purpose

`bgBuildChain` is a Python-based Papyrus build orchestrator intended to replace older per-project wrapper scripts with a single configurable build entry point.

Its active responsibilities are:

- Load build settings from `.dev/project.json`.
- Resolve direct and transitive Papyrus import directories from `import_projects`.
- Compile either one file or a whole folder tree of `.psc` files.
- Mirror source files into a deployment source tree.
- Run optional project-defined lifecycle commands around preprocessing, compilation, and final file movement.
- Assemble a deployable mod package and deliver it to a folder or zip deploy target.
- Optionally create missing output and deployment target directories for non-interactive builds.

It also contains an aspirational macro/preprocessor system, but that subsystem is not fully integrated or feature-complete.

The current development direction is:

- keep `bgs_tools.build.bgbc` as the legacy reference and compatibility path,
- move new architectural work into `bgs_tools.constellation`,
- preserve `.dev/project.json` compatibility across both entry points,
- use the staged build tree in constellation as the basis for future preprocessing work.

## How The Tool Is Invoked

The active CLI entry point is:

- `src/python/bgs_tools/build/bgbc.py`

There is also a new componentized replacement entry point:

- `src/python/bgs_tools/constellation/main.py`

The constellation entry point is invoked as:

```powershell
python -m bgs_tools.constellation --verbose
```

Typical invocation is:

```powershell
python -m bgs_tools.build.bgbc --verbose
```

Important:

- `bgs_tools` is not installed as a regular package in this workspace by default.
- When running locally from source, the caller usually needs `bgBuildChain/src/python` on `PYTHONPATH`, or an equivalent editable/install path setup.
- The default config path is `.\.dev\project.json` relative to the current working directory.
- The tool assumes it is launched from the target project root, not from `bgBuildChain` itself, when building another mod project.

Practical guidance:

- prefer `python -m bgs_tools.constellation` for new implementation and validation work,
- use `python -m bgs_tools.build.bgbc` when comparing behavior against the legacy flow,
- expect both paths to consume the same `.dev/project.json` file format.

## Current Runtime Flow

The real build flow in `src/python/bgs_tools/build/bgbc.py` is:

1. Parse CLI arguments.
2. Load `.dev/project.json` if present.
3. Merge CLI arguments over config values.
4. Expand `import_projects` recursively into additional import directories.
5. Recreate the build directory.
6. Validate the configured compiler path.
7. Run git side effects through `git_handler.build_commit()`.
8. Compile either a single file or every `.psc` under the target folder.
9. Copy source files to `copy_source_to` while preserving relative structure.
10. Copy configured plugin assets to `assets_dir`.

Notes about current behavior:

- Folder builds recurse by default and stop at the first compile failure unless `--continue-on-error` is used.
- `--filter` currently behaves as an exclusion filter, not an inclusion filter. Files are compiled when there is no pattern, or when the pattern does **not** match the absolute path.
- `build_dir` is wiped on every run.
- `output_dir` is validated interactively if it does not exist.
- `copy_source_to` mirrors source layout relative to the folder being built.

The constellation flow in `src/python/bgs_tools/constellation/main.py` is the active replacement path with a componentized implementation:

1. Parse CLI arguments and load `.dev/project.json` through `bgs_tools.constellation.config`.
2. Merge CLI values over config values and resolve recursive `import_projects`.
3. Run configured `commands.start` hooks unless this is a dry run or debug-preprocessor run.
4. Recreate `build_dir` and stage selected `.psc` files under `build_dir/src`.
5. Run the constellation preprocessor frontend over staged files unless disabled.
6. Run configured `commands.post_preprocess` hooks unless this is a dry run.
7. Compile staged files rather than original source files and track which items compiled successfully.
8. Run configured `commands.post_compile` hooks unless this is a dry run.
9. Mirror successfully compiled transpiled staged source files to the source mirror destination.
10. Package and deploy through `bgs_tools.constellation.packaging`. The behavior here forks on package mode (see below).
11. Run configured `commands.post_build` hooks unless this is a dry run.

Constellation notes:

- `build_dir` from config is honored unless `--build-dir` is explicitly provided.
- `--filter` keeps the current exclusion behavior: matching paths are skipped.
- Imported projects remain compiler import directories; they are not staged or preprocessed yet.
- An imported project's import root resolves in this order: its dev deploy destination plus `Scripts/Source` when that directory exists on disk, then legacy `copy_source_to` when it exists, then its raw source folder. Each resolution prints which path it used. Deployed source is preferred because it contains post-transpile source for files that actually compiled and persists between builds, whereas `build_dir/package` is wiped every run.
- Constellation now performs staged-file rewriting in normal builds when supported directives are present.
- The staged source root is added to the compiler import path so namespaced scripts compile correctly from `build_dir/src`.
- Staged layout must preserve a script's namespace directories, because the compiler derives a script's namespace from its path relative to the import root. Folder mode stages relative to the source folder. `--file` mode stages relative to the configured source folder when the target is inside it, and otherwise falls back to the namespace implied by its `ScriptName` declaration; non-namespaced scripts stage flat.
- Constellation was validated against `.dev/if_it_aint_broke` using the same `.dev/project.json` as legacy `bgbc.py`.
- Stable parity signals matched between the two entry points: same relative output file set, same layout, same byte lengths, and matching hashes for deterministic copied outputs.
- Raw `.pex` hashes are not a reliable byte-for-byte parity signal because repeated legacy builds also produce different `.pex` hashes.
- Source mirroring copies the post-transpile staged source file, not the original authoring source, and still mirrors only files that compiled successfully.
- `commands.post_compile` runs before source mirroring and packaging, so project-owned native build scripts can stage artifacts for the final file movement phase without adding native-build concepts to Constellation.
- `--auto-create-dirs` or `auto_create_dirs: true` creates missing Constellation output and deployment destination directories instead of prompting; it does not create source, import, compiler, or command working directories.

## Package Mode and Deploy Targets

A `deploy` section in `.dev/project.json` opts a project into package mode. Without it, the legacy packaging path runs unchanged.

In package mode Constellation assembles one Mod Organizer 2 mod-shaped tree at `build_dir/package/`, then hands it to a selected deploy target:

```text
package/
  Scripts/*.pex               compiler output
  Scripts/Source/**/*.psc     mirrored post-transpile source
  <package extras>            for example SFSE/, interface/, meshes/
  <plugin>.esm                zip targets only
  optional/<plugin>.esp       zip targets only
```

Config shape:

```json
"package": { "name": "IfItAintBroke", "extras": [ { "src": "SFSE", "dest": "SFSE" } ] },
"deploy": {
    "dev":  { "type": "folder", "dest": "C:\\...\\mods\\Mod - Development", "mode": "merge" },
    "dist": { "type": "zip", "dest": "dist", "version": "0.1.0" }
}
```

Package mode rules:

- `--target` selects the deploy target and defaults to `dev`. Selecting a target the config does not define is an error. `--target` and `--deploy-mode` are errors against a legacy config.
- Folder targets support `mode`: `merge` (default) copies each package top-level entry additively; `mirror` replaces each package-managed top-level entry at the destination first. Neither mode ever removes destination content the package does not manage, so Creation Kit plugins, `meta.ini`, and unrelated files survive both. `--deploy-mode` overrides the configured mode for one invocation and is rejected for zip targets.
- Zip targets require a `version` and produce `<dest>/<name>-<version>.zip` with package contents at the archive root. `package.name` defaults to the project directory name.
- `package.extras` destinations are package-relative; absolute or escaping destinations are rejected. There is no `remove_dest` because the package tree is rebuilt every run. A missing extra source is an error.
- Plugins are read-only to the build. Folder deploys ignore `.esm`/`.esp` entirely because the Creation Kit owns them in place in the MO2 folder. Only zip targets copy them, routing `.esm` to the archive root and `.esp` to `optional/` so MO2 leaves them disabled by default; a missing listed plugin fails the build. Repository copies of plugins are maintained by hand and Constellation never writes them.
- Anything a mod ships must be declared as a package extra. Files that exist only in a deployment destination are invisible to packaging and will be silently absent from zip archives.
- `output_dir`, `copy_source_to`, `extras`, and `assets_dir` are ignored in package mode with a warning naming the reason.

## Config Model

The main config file is `.dev/project.json` in the project being built.

Fields known to be active in the current implementation include:

- `project_namespace`
- `verbose`
- `compiler_path`
- `import_projects`
- `import_dir`
- `output_dir` (legacy mode only)
- `copy_source_to` (legacy mode only)
- `assets_dir` (legacy mode only)
- `assets`
- `build_dir`
- `commands`
- `auto_create_dirs`
- `package`
- `deploy`

Fields that exist in argument parsing but are not part of a fully realized modern flow should be treated cautiously.

Important current detail:

- `caprica_dir` is still parsed, but it is not meaningfully used in the active build execution path.

Additional current detail:

- `build_dir` is an active part of the constellation build path rather than a recreated-but-unused directory.
- `commands` is a Constellation-only lifecycle hook object. Supported canonical hooks are `start`, `post_preprocess`, `post_compile`, and `post_build`. Hook entries may be command strings, argv lists, or command objects with `command`, `cwd`, `env`, `shell`, and `name`. A direct JSON list of strings is treated as one argv command; use command objects when a hook needs multiple shell-string commands. Relative command `cwd` values resolve against the project root captured before Constellation changes directories.
- `auto_create_dirs` is a Constellation option for non-interactive builds. It bypasses the missing output/deploy destination prompt and allows file extras to create missing destination parent directories. It does not loosen validation for input paths.
- `assets` names plugin files by absolute path, normally inside the MO2 mod folder the Creation Kit writes to. In legacy mode those files are also archived into `assets_dir`; in package mode `assets` is read-only and feeds zip packaging only.
- `package` and `deploy` are Constellation-only and described under Package Mode and Deploy Targets above.

## Module Layout

### Main Orchestrator

- `src/python/bgs_tools/build/bgbc.py`
- `src/python/bgs_tools/constellation/main.py`

`bgbc.py` remains the legacy monolithic implementation and the baseline for behavior comparisons. `constellation/main.py` is the new componentized orchestration path and should be treated as the primary place for forward-looking work.

### Constellation Components

- `src/python/bgs_tools/constellation/config/`
- `src/python/bgs_tools/constellation/commands.py`
- `src/python/bgs_tools/constellation/preprocessor/`
- `src/python/bgs_tools/constellation/compile/`
- `src/python/bgs_tools/constellation/packaging/`

The boundary lines are:

- config owns argument parsing, config loading/saving, config merging, output and deploy destination validation, package/deploy normalization and target selection, and recursive import project resolution.
- commands owns lifecycle hook normalization, hook-name validation, command cwd/env handling, subprocess execution, and nonzero hook failures.
- preprocessor owns staged-file preprocessing hooks, Tree-sitter parser integration, normalized AST lifting, transform passes, emission, and debug metadata.
- compile owns file discovery, filter semantics, source staging, and compiler subprocess execution.
- packaging owns source mirroring, package tree assembly (extras and plugins), deploy targets, and the legacy extras/asset copying.

Current state of those boundaries:

- config is implemented and used by the constellation entry point.
- commands is implemented and used by the constellation entry point for `start`, `post_preprocess`, `post_compile`, and `post_build` hooks.
- compile is implemented, including staged source copying under `build_dir/src`.
- packaging is implemented for source mirroring, package assembly, folder and zip deploy targets, and the legacy extras/assets path.
- preprocessor now runs a compiler-shaped pipeline in normal builds: Tree-sitter parse adapter, normalized AST lift, transform passes, and emitter.
- helper-file output is represented in emitted-file metadata even though the first implemented transform still emits only the primary staged file.

### Compiler Layer

- `src/python/bgs_tools/build/compiler/compiler.py`
- `src/python/bgs_tools/build/compiler/constants.py`

The compiler package exists, but it currently contains duplicated or incomplete logic. The active CLI path in practice uses the `compile_script` implementation inside `bgbc.py`, not a cleanly separated compiler abstraction.

### Config Layer

- `src/python/bgs_tools/build/config/arguments.py`
- `src/python/bgs_tools/constellation/config/`

This module defines argument parsing separately, but the active CLI in `bgbc.py` currently builds its own parser inline. Treat this package as partially extracted rather than authoritative.

The constellation config package is the active structured implementation for the replacement CLI.

### Git Integration

- `src/python/bgs_tools/build/git_handler/git_handler.py`

This module is live and currently dangerous from a workflow standpoint:

- `build_commit()` performs `git add .` followed by `git commit -a -m build`.
- The module also has an unguarded example call to `commit_files(...)` at import time.
- If you are changing git behavior, treat it as user-visible and high impact.

### Preprocessor

- `src/python/bgs_tools/build/preprocessor/preprocessor.py`
- `src/python/bgs_tools/build/preprocessor/lexer/`
- `src/python/bgs_tools/build/preprocessor/parser/`
- `src/python/bgs_tools/build/preprocessor/expander/`
- `src/python/bgs_tools/build/preprocessor/scanner/`

This subsystem is only partially realized.

- `preprocess_file()` parses a source file and returns parser results.
- The CLI exposes debug and dry-run style hooks for preprocessing.
- The richer macro/include workflow appears incomplete relative to the intended design.
- Be careful not to overstate support for macro features unless you have validated them.

Constellation currently provides the active staged-tree preprocessor frontend at `src/python/bgs_tools/constellation/preprocessor/`.

The intended frontend shape is Tree-sitter CST -> normalized AST -> transform passes -> emitter. The current implementation includes a dependency-soft Tree-sitter adapter: it records parser availability metadata when `tree_sitter` and a Papyrus language module are installed, and it continues to run the current transforms when they are not installed.

- Supported directive: `$LinkQuest(PLUGIN_FILE, QUEST_ID)`.
- The directive is lifted into the normalized AST, removed from the emitted staged file, and a generated global `GetSelf()` function is appended to the end of the staged file.
- The generated return type and cast are derived directly from the file's declared `ScriptName`.
- The directive's first argument supplies the plugin filename used in the generated `Game.GetFormFromFile(...)` call.
- Only one `$LinkQuest(...)` directive is supported per file in the current implementation.
- Source mirroring copies the emitted staged file, so mirrored source contains generated Papyrus rather than the original directive syntax.
- Future preprocessing work should continue to land in the constellation staged-tree flow first unless a task explicitly targets the legacy path.

## Includes And Namespace Rewriting

There is dormant code in `bgbc.py` for include copying and `ScriptName` rewriting:

- `copy_includes()`
- `delete_includes()`
- `change_scriptname()`

That path is currently commented out in the main folder-build execution flow. The idea appears to have been:

- copy included scripts into a build tree,
- rewrite `ScriptName` values to match their generated namespace path,
- compile against the generated tree.

Treat this as unfinished behavior unless you are explicitly restoring or redesigning it.

## Working Assumptions For Future Changes

- The project is Windows-first and path handling reflects that.
- Target consumers are Papyrus projects with mod-manager deployment directories.
- The currently proven use case is building other Starfield Papyrus projects from their own project roots.
- Recursive `import_projects` resolution is part of the intended shared-library workflow.
- Constellation is the preferred vehicle for architectural changes, parity work, and future preprocessing support.

## Known Risks And Oddities

- The README at the project root is currently unrelated to the actual tool.
- There is duplicated logic between `bgbc.py` and the `compiler` or `config` packages.
- There is also intentional overlap between legacy `bgbc.py` behavior and the new constellation packages while parity is maintained.
- The git handler has side effects both at import time and during normal builds.
- Some defaults still reflect older Caprica-era assumptions even when the configured compiler is the Creation Kit Papyrus compiler.
- Interactive directory prompts in `verify_or_create_directory()` remain the default and can make automation awkward unless Constellation is run with `--auto-create-dirs` or `auto_create_dirs: true`.
- The preprocessor frontend is present, but the Papyrus grammar is not complete yet.
- The constellation preprocessor has Tree-sitter integration points, but this repository does not yet ship a compiled Papyrus Tree-sitter grammar module.
- `$LinkQuest(...)` is now represented through the normalized frontend pipeline, but its directive recognition is still intentionally narrow while the real Papyrus grammar grows.
- The Papyrus compiler does not appear to emit deterministic `.pex` binaries across repeated identical builds, so parity validation should compare stable output shape and copied-file results rather than raw `.pex` hashes alone.
- `--file` single-file mode previously staged from the target file's parent directory, discarding namespace directories; that is fixed. It now stages relative to the configured source folder when the file is inside it, and otherwise derives the staged path from the script's `ScriptName` declaration.
- Import resolution through a dependency's dev deploy destination checks only that the directory exists. It does not build the dependency and does not detect staleness, so an out-of-date dependency silently hands stale source to its importers.

## Guidance For Copilot When Editing This Project

- Start by checking `src/python/bgs_tools/build/bgbc.py` before touching helper modules.
- If you move logic out of `bgbc.py`, keep runtime behavior identical unless the task explicitly authorizes behavior changes.
- If you change argument handling, keep `.dev/project.json` compatibility in mind.
- If you change import resolution, validate transitive `import_projects` behavior.
- If you change file-copy behavior, preserve relative source layout unless the task says otherwise.
- If you touch git integration, warn clearly about behavioral impact and verify whether automatic commits are still intended.
- If you improve the preprocessor, document exactly which directives or flows are now supported.
- For new work on the replacement CLI, prefer `bgs_tools.constellation` over expanding the legacy `bgbc.py` monolith unless the task explicitly targets legacy behavior.
- When validating replacement behavior, use the same project root and same `.dev/project.json` for both entry points whenever practical.
- When comparing compiled outputs, do not assume `.pex` hashes are stable across runs.
- When testing new preprocessing features, prefer a copied fixture project so real source files can be modified without touching the original fixture.
- When changing packaging or deploy behavior, verify against a real deployment destination by capturing a file list with hashes before and after. Compare plugins and mirrored source by hash, and compare `.pex` output by file set only.
- Treat deployment destinations as shared space. Verify that content Constellation does not manage — Creation Kit plugins, `meta.ini`, unrelated files — is still present and unmodified after a deploy, including in `mirror` mode.

## Update Triggers

Update this file whenever any of the following change:

- the active CLI entry point,
- which CLI path is preferred for new work,
- the config schema or meaning of config fields,
- the way `import_projects` are resolved,
- the compiler invocation path,
- the source mirroring, package assembly, or deploy target behavior,
- the status or scope of the preprocessor,
- the git behavior during builds,
- the recommended local invocation method.
