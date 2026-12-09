# bgBuildChain

A Python-based **Papyrus build orchestrator** for Bethesda modding projects, for Starfield and Skyrim Special Edition. It replaces per-project wrapper scripts with one configurable entry point that compiles Papyrus, mirrors source, runs project-defined lifecycle hooks, and assembles + deploys a mod package.

Licensed MPL-2.0.

## Entry points

Two CLIs, both consuming the same `.dev/project.json`:

| Entry point | Status | Invocation |
|---|---|---|
| `bgs_tools.constellation` | **active / preferred** — componentized; all forward-looking work | `python -m bgs_tools.constellation --verbose` |
| `bgs_tools.build.bgbc` | legacy monolith, kept as the behavior baseline | `python -m bgs_tools.build.bgbc --verbose` |

Run it from **the project being built**, not from `bgBuildChain`:

```powershell
$env:PYTHONPATH = 'F:\Mod Files\Starfield\Projects\bgBuildChain\src\python'
python -m bgs_tools.constellation --verbose
```

- `bgs_tools` is not installed as a package here, so `bgBuildChain/src/python` must be on `PYTHONPATH`
  (or set up an equivalent editable install).
- The config path defaults to `.\.dev\project.json`, relative to the current directory.

## What a Constellation build does

1. Load `.dev/project.json`, merge CLI arguments over it, resolve `import_projects` recursively.
2. Run `commands.start` hooks.
3. Recreate `build_dir` and stage the selected `.psc` files under `build_dir/src`, preserving each
   script's namespace directories (the compiler derives a namespace from the path relative to the import root).
4. Run the preprocessor frontend over the staged files.
5. Run `commands.post_preprocess` hooks.
6. Compile the **staged** files rather than the originals, tracking which succeeded.
7. Run `commands.post_compile` hooks — where a project's own native/SFSE build script stages its artifacts,
   so native builds stay outside Constellation's concerns.
8. Mirror the compiled, post-transpile staged source to the source-mirror destination.
9. Assemble and deploy the package.
10. Run `commands.post_build` hooks.

## Configuration (`.dev/project.json`)

Active fields: `project_namespace`, `verbose`, `game`, `compiler_path`, `import_projects`, `import_dir`, `build_dir`, `commands`, `auto_create_dirs`, `assets`, `package`, `deploy`. Legacy-mode only: `output_dir`, `copy_source_to`, `assets_dir`.

`game` is `starfield` or `skyrim` and defaults to `starfield`. It selects the Papyrus flags file, `Starfield_Papyrus_Flags.flg` or `TESV_Papyrus_Flags.flg`, and is passed to Caprica as its `--game` argument. The `--game` option overrides it for one run.

In legacy mode `output_dir` defaults to a Starfield Mod Organizer path. A legacy-mode build whose `game` is not `starfield` and which sets no `output_dir` exits 1.

`commands` is a Constellation-only lifecycle hook object. Canonical hooks are `start`, `post_preprocess`,
`post_compile`, and `post_build`. Entries may be command strings, argv lists, or command objects with
`command` / `cwd` / `env` / `shell` / `name`; a relative `cwd` resolves against the project root captured
before Constellation changes directories.

Constellation sets the variables below in the environment of every hook it runs. In legacy mode only `CONSTELLATION_HOOK`, `CONSTELLATION_PROJECT_ROOT`, `CONSTELLATION_BUILD_DIR` and `CONSTELLATION_GAME` are set. A variable not set for a run is removed from the hook's environment, including a copy inherited from Constellation's own environment. These values override a same-named key in a command's `env`.

| Variable | Value | Set |
|---|---|---|
| `CONSTELLATION_HOOK` | Canonical hook name: `start`, `post_preprocess`, `post_compile` or `post_build` | Every run |
| `CONSTELLATION_PROJECT_ROOT` | Project root, captured before Constellation changes directories | Every run |
| `CONSTELLATION_TARGET` | Selected deploy target name, such as `dev` or `dist` | Package mode |
| `CONSTELLATION_TARGET_TYPE` | Deploy target type: `folder` or `zip` | Package mode |
| `CONSTELLATION_BUILD_DIR` | Absolute `build_dir` | Every run |
| `CONSTELLATION_PACKAGE_ROOT` | `build_dir/package` | Package mode |
| `CONSTELLATION_DEPLOY_DEST` | The target's `dest`, a relative configured path resolved against the project root, or the path entered at the missing-destination prompt | Package mode |
| `CONSTELLATION_ARCHIVE_PATH` | `<dest>/<name>-<version>.zip` | Zip targets |
| `CONSTELLATION_PACKAGE_NAME` | `package.name`, defaulting to the project directory name | Package mode |
| `CONSTELLATION_VERSION` | The zip target's `version` | Zip targets |
| `CONSTELLATION_GAME` | `starfield` or `skyrim` | Every run |

### Package mode

A `deploy` section opts a project into package mode; without it the legacy packaging path runs unchanged.
Constellation assembles one Mod Organizer 2 mod-shaped tree at `build_dir/package/`, then hands it to the
selected deploy target:

```json
"package": { "name": "MyMod", "extras": [ { "src": "SFSE", "dest": "SFSE" } ] },
"deploy": {
    "dev":  { "type": "folder", "dest": "C:\\...\\mods\\MyMod - Development", "mode": "merge" },
    "dist": { "type": "zip", "dest": "dist", "version": "0.1.0" }
}
```

- `--target` selects the deploy target and defaults to `dev`.
- Folder targets support `mode`: `merge` (additive, the default) or `mirror` (replace each package-managed
  top-level entry first). Neither mode removes destination content the package does not manage, so Creation
  Kit plugins, `meta.ini`, and unrelated files survive both.
- Zip targets require a `version` and produce `<dest>/<name>-<version>.zip` with contents at the archive root.
- Anything the mod ships must be declared as a package extra — files that exist only in a deploy destination
  are invisible to packaging and will be silently absent from archives.
- Plugins are read-only to the build. Folder deploys ignore `.esm`/`.esp` (the Creation Kit owns them in
  place); only zip targets copy them, routing `.esp` to `optional/`.

## Preprocessor

A compiler-shaped frontend over the staged tree: Tree-sitter CST → normalized AST → transform passes →
emitter. It is deliberately narrow so far — do not assume broader macro support than is listed here.

- Supported directive: **`$LinkQuest(PLUGIN_FILE, QUEST_ID)`** — lifted out of the emitted staged file and
  replaced by a generated global `GetSelf()` that returns `Game.GetFormFromFile(...)` cast to the script's
  declared `ScriptName`. One directive per file.
- The Papyrus grammar is incomplete, and no compiled Papyrus Tree-sitter grammar module ships here; the
  adapter records parser availability and still runs the current transforms when it is absent.
- Source mirroring copies the emitted staged file, so mirrored source contains generated Papyrus rather than
  the original directive.

The older `bgs_tools/build/preprocessor/` (ply lexer/parser/expander) is only partially realized. New
preprocessing work goes into the Constellation staged-tree flow.

## Layout

```text
src/python/bgs_tools/
  constellation/     active orchestrator — config, commands, preprocessor, compile, packaging
  build/             legacy bgbc.py monolith + compiler, config, git_handler, preprocessor
tests/               Constellation unit tests
docs/plans/          design plans
.dev/instructions/   BGBuildChain.instructions.md — authoritative architecture/workflow doc
```

## Caveats

- **The legacy `bgbc.py` path has git side effects**: `build_commit()` runs `git add .` followed by
  `git commit -a -m build`, and the module has an unguarded example call at import time. Constellation does
  not do this.
- `--filter` is an **exclusion** filter — a file is compiled when the pattern does *not* match its path.
- `build_dir` is wiped on every run.
- Missing output/deploy destinations prompt interactively unless `--auto-create-dirs` or
  `auto_create_dirs: true` is set.
- The Papyrus compiler does not emit deterministic `.pex` across repeated identical builds, so compare
  output shape and copied files rather than raw `.pex` hashes.
- There is duplicated logic between `bgbc.py` and the extracted `compiler` / `config` packages; some of it is
  intentional overlap while parity is maintained.
- Windows-first; path handling reflects that.

## Requirements

Python with `ply>=3.11` and `tree-sitter>=0.22` (see `requirements.txt`), plus a Papyrus compiler — Caprica or the Creation Kit compiler — configured through `compiler_path`. Constellation treats the compiler as Caprica when the executable's filename stem is `caprica`, in any case. The Creation Kit compiler is per game, and so are the import directories: Skyrim Special Edition keeps its sources and `TESV_Papyrus_Flags.flg` at `Data\Source\Scripts`, Starfield keeps its sources and `Starfield_Papyrus_Flags.flg` at `Data\Scripts\Source`.

---

`.dev/instructions/BGBuildChain.instructions.md` is the authoritative reference for architecture, module
boundaries, current status, and known limitations.
