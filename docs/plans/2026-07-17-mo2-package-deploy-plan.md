# MO2 Package Assembly and Deploy Targets Plan

Plan Date: 2026-07-17

## Goal

Replace constellation's ad-hoc writes into Mod Organizer 2 mod folders with a two-phase model: every build first assembles a canonical MO2-mod-shaped package tree inside the build directory, then a selected **deploy target** decides what happens to it — a **dev** build syncs it into a configured folder (the current MO2 workflow), a **dist** build produces a versioned zip archive. Fomod generation becomes a future additive step on top of the same package tree.

## Background and Current Behavior

Today the MO2 mod folder is an emergent side effect of four independent config knobs, each holding an absolute path into MO2 and executing at a different lifecycle point:

- `output_dir` — the compiler writes `.pex` files directly into `...\mods\<Mod> - Development\Scripts` (`compile_build_items` in `compile/`).
- `copy_source_to` — `mirror_successful_sources` in `main.py` copies staged source per-file into `...\Scripts\Source` after compile.
- `extras` — `copy_extras` performs arbitrary `src → dest` copies (e.g. the project `SFSE/` tree) with absolute MO2 destinations and an opt-in `remove_dest` flag.
- `assets` — flows the **opposite** direction: copies `.esm`/`.esp` files *from* the MO2 dev folder *back into* the repo `assets_dir` (the Creation Kit's source of truth for plugins is the MO2 dev folder itself; this step archives them into the repo).

The package never exists as a first-class artifact anywhere.

## Design Decisions (settled 2026-07-17)

1. **Plugins**: `assets` remains the plugin channel, and in package mode it is **read-only**. Dev deploys **exclude** plugins entirely (the CK owns them in place in the MO2 dev folder). Dist builds **include** them with MO2-aware placement: `.esm` files at the package root, `.esp` files under `optional/` so MO2 does not enable them by default. *(Amended 2026-07-18: the reverse-flow `copy_assets` archival does **not** run in package mode. Repository copies of plugins are maintained by hand — the build never writes them. `assets_dir` is therefore ignored in package mode.)*
2. **Dependency import resolution**: cross-project imports resolve through a dependency's **dev deploy destination** (`deploy.dev.dest` + `Scripts\Source`) instead of `copy_source_to`. This supersedes Phase 8 of `docs/plans/2026-07-16-papyrus-superset-frontend-plan.md`, which must be amended.
3. **Dev deploy sync semantics**: a per-target `mode` of `"merge"` (default) or `"mirror"`. Merge is additive copy-over. Mirror replaces each package top-level entry in the destination before copying, leaving everything else in the destination (CK-owned plugins, unrelated files) untouched.
4. **`remove_dest` is removed from extras**: inside the package tree, every destination is intrinsically fresh (the package directory is recreated each build), so the flag is meaningless in the new model. Files are always overwritten; directories are always assembled clean. Legacy mode (see Stage 1) keeps honoring the flag unchanged.

## Config Schema

New sections in `.dev/project.json` (presence of `deploy` opts a project into the new model):

```json
"package": {
    "name": "IfItAintBroke",
    "extras": [ { "src": "SFSE", "dest": "SFSE" } ]
},
"deploy": {
    "dev":  { "type": "folder", "dest": "C:\\...\\mods\\If It Aint Broke - Development", "mode": "merge" },
    "dist": { "type": "zip", "dest": "dist", "version": "1.0.0" }
}
```

- `package.name` — archive base name for dist builds (`<name>-<version>.zip`). Defaults to the last path component of the project root.
- `package.extras` — same `src`/`dest` shape as today, but `dest` is **package-relative**. `src` remains project-root-relative or absolute. No `remove_dest`.
- `deploy.dev.mode` — `"merge"` (default) or `"mirror"` per decision 3.
- `deploy.dist.dest` — directory for the produced zip, project-root-relative or absolute. Created automatically.
- `deploy.dist.version` — version string for the archive name. (Future: derive from git tag.)
- In the new model, top-level `output_dir`, `copy_source_to`, `extras`, and `assets_dir` are ignored with a warning if present. `assets` is read-only: it names the plugin files to ship in dist archives and is never written back to the repository.

Package tree layout assembled under `build_dir/package/`:

```text
package/
  Scripts/*.pex               ← compiler output
  Scripts/Source/**/*.psc     ← mirrored staged source (post-preprocess)
  SFSE/...                    ← package extras
  <plugin>.esm                ← dist target only, from assets
  optional/<plugin>.esp       ← dist target only, from assets
```

## Stage 1: Config Schema and Mode Detection

### Step 1.1: Parse `package` and `deploy` sections into `BuildConfig`

**Action Directive:**

Extend `config/resolver.py` (`BuildConfig` and `resolve_config`) to parse the `package` and `deploy` sections, with a `package_mode` boolean derived from the presence of `deploy`.

**Rationale:**

The new model must coexist with existing configs. A single explicit opt-in signal (`deploy` present) keeps legacy projects building bit-for-bit identically until they migrate, and avoids half-migrated ambiguity.

**Technical Implementation:**

- Add `package_name`, `package_extras`, `deploy_targets` (normalized dict), and `package_mode` to `BuildConfig`.
- Normalize each deploy target: validate `type` (`folder` | `zip`), require `dest`, default `mode` to `"merge"` for folder targets, reject `mode` on zip targets.
- When `package_mode` is true: warn (do not fail) if top-level `output_dir`, `copy_source_to`, or legacy `extras` are also present, and ignore them; skip the interactive `verify_or_create_directory("output", ...)` call — the package path lives inside `build_dir` and is always auto-created; validate the dev `dest` directory instead (honoring `auto_create_dirs`) only when the dev target is actually selected.
- When `package_mode` is false: resolve exactly as today. No behavior change of any kind for legacy configs, including `extras`' `remove_dest`.

### Step 1.2: Add the `--target` CLI flag

**Action Directive:**

Add `--target {dev,dist}` (default `dev`) to `config/arguments.py`, plus `--deploy-mode {merge,mirror}` as a CLI override of the dev target's configured mode.

**Rationale:**

Target selection is a per-invocation decision, not project configuration. The mode override lets a one-off "clean up my MO2 folder" mirror deploy run without editing config.

**Technical Implementation:**

- `--target` participates in the normal CLI-over-config merge. Selecting `--target dist` when the config has no `dist` deploy target is an error with a clear message; same for `dev`.
- `--target` is only meaningful in package mode; using it against a legacy config is an error pointing at the migration path.

## Stage 2: Package Assembly

### Step 2.1: Redirect compile output and source mirroring into the package tree

**Action Directive:**

In package mode, compile into `build_dir/package/Scripts` and mirror staged source into `build_dir/package/Scripts/Source`, using the existing `compile_build_items` and `mirror_source` machinery unchanged.

**Rationale:**

The compiler and mirror code already parameterize their destinations (`output_dir`, `copy_source_to`). Redirecting those parameters at the orchestration layer in `main.py` gets the package tree for free without touching `compile/` or `mirror_source` internals.

**Technical Implementation:**

- `prepare_build_dir` already wipes `build_dir`; ensure `build_dir/package/Scripts` exists before compiling.
- In `main.py`, compute `effective_output_dir` and `effective_copy_source_to` from `package_mode` and thread them through `compile_items` and `mirror_successful_sources`.
- Source mirroring rules are unchanged: post-preprocess staged text, successfully compiled files only.

### Step 2.2: Assemble package extras

**Action Directive:**

Add `assemble_extras(package_extras, package_root, project_root)` to `packaging/` — copy each extra's `src` to `package_root/<dest>` with no `remove_dest` concept.

**Rationale:**

The package directory is recreated every build, so destinations are intrinsically clean (decision 4). This deletes the most dangerous behavior in the current pipeline — `copy_extras` running `shutil.rmtree` against absolute MO2 paths.

**Technical Implementation:**

- Resolve relative `src` against the project root; reject `dest` values that escape the package root (`..`, absolute paths) with a clear config error.
- Reuse `recursive_copy` for the actual copy. Directories merge into the fresh tree; files overwrite.
- Lifecycle hooks are untouched: e.g. IIAB's `post_compile` Godot widget build keeps writing into the project `SFSE/` tree, and the extras step then pulls it into the package exactly as `copy_extras` does today — same ordering (`post_compile` runs before packaging steps).

### Step 2.3: Package plugins for dist builds

**Action Directive:**

Add `assemble_plugins(assets, package_root)` — dist target only — placing each `.esm` at the package root and each `.esp` under `optional/`.

**Rationale:**

Decision 1: dev builds never touch plugins (CK owns them in the MO2 dev folder); dist archives must ship them, with the `.esp` variants hidden by default in MO2 via the `optional/` convention.

**Technical Implementation:**

- Source the plugin files from the configured `assets` paths directly (the MO2 dev folder copies — the CK's most current output).
- On a dist build, a missing listed asset is a **hard error** — a dist zip missing its plugin is broken by construction.
- Route by extension: `.esm` → `package_root/`, `.esp` → `package_root/optional/`. Any other extension → package root, with a note in verbose output.
- Do **not** run the `copy_assets` archival step in package mode: the build never writes plugins back into the repository. Legacy mode keeps it unchanged.

## Stage 3: Deploy Targets

### Step 3.1: Implement the folder (dev) deployer

**Action Directive:**

Add `deploy_folder(package_root, dest, mode, auto_create_dirs)` to a new `packaging/deploy.py`.

**Rationale:**

This single function replaces today's four scattered MO2 writes with one auditable code path, and encodes decision 3's merge/mirror semantics.

**Technical Implementation:**

- `merge` (default): for each top-level entry of the package tree, `recursive_copy` into `dest` (`dirs_exist_ok`, files overwrite). Never deletes anything.
- `mirror`: for each top-level entry of the package tree, remove the corresponding entry in `dest` (file or directory) if present, then copy. Entries in `dest` that have no counterpart in the package — CK-owned plugins, MO2 metadata, anything else — are never touched.
- Create `dest` if missing when `auto_create_dirs` is set; otherwise use the existing interactive `verify_or_create_directory` flow.

### Step 3.2: Implement the zip (dist) deployer

**Action Directive:**

Add `deploy_zip(package_root, dest_dir, name, version)` producing `dest_dir/<name>-<version>.zip` with the package tree contents at the zip root.

**Rationale:**

A zip of the package tree is directly installable by MO2. Root-level layout (no wrapping folder) is the standard MO2-friendly shape and the base the future fomod step builds on.

**Technical Implementation:**

- Use `shutil.make_archive` (or `zipfile` walk) rooted at `package_root`; contents at archive root, no top-level wrapper directory.
- Create `dest_dir` if missing (always — dist output dirs are build products). Overwrite an existing archive of the same name; the package tree is fresh each build, so the zip is too.
- `Scripts/Source` ships in the dist zip by default (normal for Papyrus mods). A future exclusion option can be added if ever needed.
- Print the final archive path prominently at end of build.

### Step 3.3: Wire target dispatch into `main.py`

**Action Directive:**

In package mode, replace the `mirror_successful_sources` + `copy_extras` + `copy_assets` tail of `main()` with: mirror into package → assemble extras → (dist only) assemble plugins → dispatch the selected deploy target → `post_build` hooks.

**Rationale:**

`main.py` is the orchestration layer; the lifecycle should read plainly as build → package → deploy, with hooks in their current positions.

**Technical Implementation:**

- Hook ordering is preserved: `start` → stage/preprocess → `post_preprocess` → compile → `post_compile` → *(package assembly + deploy)* → `post_build`. `post_build` therefore now runs after deployment in package mode, same relative position as today (after extras/assets).
- Legacy mode keeps the existing tail verbatim.
- Dry-run levels (`collectFiles`, `preprocess`) short-circuit before any packaging, unchanged.

## Stage 4: Dependency Import Resolution Through the Dev Deploy Destination

### Step 4.1: Resolve imports via `deploy.dev.dest`

**Action Directive:**

Update `get_project_imports` in `config/resolver.py`: when an imported project's `project.json` defines `deploy.dev.dest` and `<dest>\Scripts\Source` exists on disk, use that directory as the project's import root; otherwise fall back to its raw source folder (`folder`, default `src\papyrus`).

**Rationale:**

Decision 2. The dev deploy destination always contains post-preprocess, successfully-compiled source — exactly what an importing project's compiler should see once superset syntax exists. It is also persistent (unlike `build_dir/package`, which is wiped each build), making it a stable resolution point.

**Technical Implementation:**

- Check `deploy.dev.dest` first; then, for not-yet-migrated dependencies, keep the `copy_source_to` fallback; finally the raw source folder. Recursion and dedup behavior are unchanged.
- Emit a verbose line stating which resolution path each import used, so stale-deploy confusion is diagnosable.
- Keep the clearer missing-`project.json` error already specified in the superset frontend plan.

### Step 4.2: Amend the superset frontend plan

**Action Directive:**

Update Phase 8 of `docs/plans/2026-07-16-papyrus-superset-frontend-plan.md` to state that import resolution targets the dependency's `deploy.dev.dest` (with `copy_source_to` retained only as a legacy fallback), superseding the copy_source_to-primary design, with a pointer to this plan.

**Rationale:**

Two active plan documents must not disagree about the import-resolution contract.

## Stage 5: Consumer Migration

### Step 5.1: Migrate the three consumer configs

**Action Directive:**

Rewrite `.dev/project.json` for `libpharasyte`, `pharasyte_widget_host`, and `if_it_aint_broke` (in that dependency order) to the `package`/`deploy` schema.

**Rationale:**

All three are owned locally; migrating them retires the legacy path in practice and exercises the dependency-resolution change end-to-end across the real diamond (`if_it_aint_broke` → `libpharasyte` both directly and via `pharasyte_widget_host`).

**Technical Implementation:**

- `output_dir`/`copy_source_to` collapse into `deploy.dev.dest` = the existing MO2 mod folder root (e.g. `...\mods\Libpharasyte - Development`).
- IIAB's SFSE extra becomes `package.extras: [{ "src": "SFSE", "dest": "SFSE" }]`.
- IIAB's `assets` list is unchanged (still MO2 dev-folder paths) and now also drives dist plugin placement.
- While editing IIAB and widget_host: remove the stale `F:\Mod Files\Starfield\Projects\pharasyte_message_bridge` entries from `import_projects` (renamed to `pyxis_message_bridge` on 2026-07-05; it has no constellation config and is not a build dependency), which currently crashes `get_project_imports`.

### Step 5.2: Run a full dev deploy of each migrated project

**Action Directive:**

Build each migrated project with `--target dev` and diff the resulting MO2 mod folder state against pre-migration expectations.

**Technical Implementation:**

- Verify `.pex` files land in `<dest>\Scripts`, source in `<dest>\Scripts\Source`, IIAB's SFSE tree in `<dest>\SFSE`, and that plugins/MO2 metadata in the dev folders are untouched.
- Verify IIAB's compile resolves libpharasyte imports through libpharasyte's dev deploy destination (check the new verbose resolution line).

## Stage 6: Validation

*Trimmed 2026-07-18.* The scenarios originally planned for a scratch fixture were covered during implementation and Stage 5 execution, so only the genuinely unexercised case was run separately.

Already covered, no fixture run needed:

- Package tree shape, dist zip structure and naming, missing-asset hard failure, `merge` preserving stray destination files, and `--target dist` against a config without a dist target — all covered by unit tests in `tests/test_constellation_package_*.py`, and the first three additionally by the live `if_it_aint_broke` dev and dist builds.
- Legacy-config regression — covered by unit tests plus the Phase 0 baseline, which built `libpharasyte` on its legacy config against the post-Stage-4 code.

### Step 6.1: Live mirror-mode deploy

**Action Directive:**

Exercise `mirror` mode against a real MO2 deployment destination, since it was previously only unit-tested.

**Technical Implementation:**

Ran against `libpharasyte` (no plugins, backed up in Phase 0): planted a stale `.pex` and a stale `.psc` inside the package-managed `Scripts/` tree plus an unmanaged file at the destination root, then deployed with `--deploy-mode mirror`.

Result: both stale files removed, `unmanaged-note.txt` and `meta.ini` preserved, and all 16 `.pex`/`.psc` redeployed intact. Confirms mirror replaces package-managed top-level entries only and never touches unmanaged destination content.

## Stage 7: Documentation and Checkpoints

### Step 7.1: Update project instructions

**Action Directive:**

Update `.dev/instructions/BGBuildChain.instructions.md` to document package mode, the package tree layout, `package`/`deploy` schema, `--target`/`--deploy-mode`, merge/mirror semantics, plugin handling (dev excludes, dist includes with `optional/` routing), the import-resolution change, and the legacy fallback.

**Rationale:**

The repository instructions explicitly require updates when config fields, output behavior, or validation guidance change.

### Step 7.2: Commit checkpoints by stage

**Action Directive:**

Checkpoint per stage; split any stage exceeding roughly 300 changed lines.

## Appendix: Follow-Up Defect — `--file` mode flattens namespaced scripts (found and fixed 2026-07-18)

> **Fixed.** Implemented as described below: `stage_single_file(...)` now takes the whole `BuildConfig`, stages relative to the configured source folder when the target is inside it, and otherwise derives the staged path from the script's `ScriptName` declaration via the new `stage_source_file_at(...)` helper. Non-namespaced and out-of-tree plain scripts keep the old flat behavior. Covered by `tests/test_constellation_single_file_staging.py`; verified live by rebuilding the script that originally failed. The `os.chdir` watch item turned out to be inert.


Discovered while fixing an unrelated compile error during Stage 5 Phase 3. Not caused by the package/deploy work; pre-existing and independent of package mode.

### Symptom

```
python -m bgs_tools.constellation --file "src\papyrus\pharasyte\iiab\gameplay\GravJumpTransitSimulationQuest.psc"
=> build\src\GravJumpTransitSimulationQuest.psc(0,0): filename does not match script name:
   pharasyte:iiab:gameplay:gravjumptransitsimulationquest
```

The same script compiles cleanly in folder mode. Single-file mode is therefore unusable for any namespaced script, which is every script in `if_it_aint_broke`, `libpharasyte`, and `pharasyte_widget_host`.

### Root cause

`stage_single_file(...)` in `main.py` sets `source_root = os.path.dirname(file_path)` — the file's immediate parent directory. `stage_source_files(...)` then computes `relative_path = os.path.relpath(original_path, source_root)`, which collapses to the bare filename, so the file stages to `build\src\<basename>.psc` with its namespace directories discarded.

`stage_folder(...)` does not have this problem because it passes the whole source folder as `source_root`, so relative paths retain `pharasyte\iiab\gameplay\...`.

The Papyrus compiler derives a script's expected namespace from its path relative to the import root. Since `compile_items(...)` prepends the staged root (`build_dir\src`) to the import path, a script declaring `ScriptName pharasyte:iiab:gameplay:GravJumpTransitSimulationQuest` must be staged at `build\src\pharasyte\iiab\gameplay\GravJumpTransitSimulationQuest.psc`. Flattening breaks that contract.

### Second-order effect

The same flattening corrupts source mirroring. `mirror_successful_sources(...)` computes the deploy-relative path from `item.stage_root`, so a single-file build publishes the script to `Scripts\Source\<basename>.psc` instead of `Scripts\Source\pharasyte\iiab\gameplay\<basename>.psc` — a stray duplicate at the mirror root, in both legacy and package mode. Any fix must correct staging (the shared root cause), not special-case the compiler invocation.

`run_debug_preprocessor(...)` also calls `stage_single_file(...)` and inherits the same flattening.

### Proposed fix

Resolve the single-file `source_root` the same way folder mode does, instead of from the file's parent:

1. Compute the source folder with the existing precedence — CLI `--folder` > `project.json` `folder` > `DEFAULT_SRCDIR` — resolved against the project root.
2. If the target file is inside that folder, use the folder as `source_root` so `relpath` preserves the namespace directories.
3. If it is not inside (an absolute path to a file elsewhere), fall back to today's parent-directory behavior, which is already correct for non-namespaced scripts.

Preferred handling for case 3 when the out-of-tree file *is* namespaced: parse the `ScriptName` declaration and synthesize the namespace directories under the stage root (`pharasyte:iiab:gameplay:X` → `pharasyte\iiab\gameplay\X.psc`). This derives the staged layout from the compiler's actual contract rather than from directory conventions, and the preprocessor already parses `ScriptName` for `$LinkQuest(...)`, so the capability exists. Failing that, emit a clear error naming the mismatch instead of letting the compiler produce its cryptic message.

Watch item: `stage_single_file(...)` calls `os.chdir(source_root)`; the fix changes that working directory from the file's parent to the source folder root (matching folder mode). Config paths are absolutized during resolution and hooks use `build_config.project_root`, so this should be safe, but it needs verification rather than assumption.

### Validation

- Single-file build of a namespaced script compiles and stages to the correct namespace path.
- Its mirrored source lands at the correct nested path, with no stray file at the mirror root.
- Single-file build of a non-namespaced script still works.
- `--debug-preprocessor` on a namespaced file stages to the same corrected path.
- Folder-mode builds are unchanged.

## Future Work (explicitly out of scope)

- **Fomod generation**: write `fomod/ModuleConfig.xml` + `info.xml` into the package tree before `deploy_zip`, driven by a `package.fomod` config section.
- **Version from git tag**: derive `deploy.dist.version` from `git describe` when unset.
- **Legacy path retirement**: once all consumers are migrated and stable, delete the legacy tail in `main.py` and the deprecated config keys.
- **`--file` mode namespace fix**: see the follow-up defect appendix above. Independent of package mode; can land before or after the remaining stages.

## Appendix: Stage 5 Execution Plan (added 2026-07-18)

Ground truth at planning time: all three consumer `project.json` files are git-tracked in their own repos (libpharasyte and if_it_aint_broke force-track them past a `.dev` ignore rule), which makes config revert the primary back-out mechanism. `pharasyte_widget_host`'s SFSE extra source (`build\release-dist\SFSE`) is regenerated by its post_compile Godot hook each run, after the build-dir wipe and before extras assembly, so the package-mode ordering holds.

### Phase 0 — Pre-flight (read-only)

1. Confirm clean working trees in all three consumer repos; commit/stash unrelated dirt first so the migration edit is the only delta.
2. Zip full backups of the three MO2 dev mod folders (`Libpharasyte - Development`, `Pharasyte Widget Host - Development`, `If It Aint Broke - Development`) to the session scratchpad, timestamped.
3. Confirm the Creation Kit (and game) are closed so plugin files cannot change mid-migration.
4. Baseline build of libpharasyte on its current legacy config to prove the pre-migration pipeline is green. if_it_aint_broke and pharasyte_widget_host cannot be baselined: both crash on the stale `pharasyte_message_bridge` import path (this migration fixes that).
5. Capture "before" manifests (recursive file list + SHA-256) of the three MO2 folders. Comparison rules: plugins and `Scripts\Source` compare by hash; `.pex` files compare by file set only (Papyrus compilation is not byte-deterministic).

### Phase 1 — libpharasyte

1. Config edit: drop `output_dir`/`copy_source_to`; add `package.name` and a dev folder deploy target for its MO2 folder. No dist target (no plugins/assets).
2. `--dry-run-level collectFiles`, then a full dev build.
3. Verify vs manifest: `Scripts\Source` hashes unchanged, `.pex` file set unchanged, no new top-level entries.
4. Commit the config change in the libpharasyte repo.

### Phase 2 — pharasyte_widget_host

1. Config edit: remove the stale `pharasyte_message_bridge` from `import_projects`; drop `output_dir`/`copy_source_to`/`extras`; add `package` (name + SFSE extra from `build\release-dist\SFSE`) and a dev folder target.
2. Dry-run, then full dev build. The import-resolution line must show libpharasyte resolving `using dev deploy source`.
3. Contingency: if compilation fails on script names that used to come from the message bridge, add the Pyxis scripts' location to `import_dir` as an interim and flag a pyxis constellation config as follow-up.
4. Verify vs manifest, commit.

### Phase 3 — if_it_aint_broke

1. Config edit: `import_projects` = libpharasyte + pharasyte_widget_host; drop `output_dir`/`copy_source_to`/`extras`; add `package` (name + SFSE extra) and both deploy targets (`dev` folder; `dist` zip, placeholder version 0.1.0). Keep `assets`/`assets_dir`, `filter`, and the widget hook unchanged.
2. Dry-run, then full dev build. Verify both import lines resolve via dev deploy source, plugins hash-identical in MO2, and `assets` archival still lands in the repo `assets\` dir.
3. Dist build (`--target dist`): inspect the zip for `Scripts\`, `Scripts\Source\`, `SFSE\`, both `.esm` at root, both `.esp` under `optional\`.
4. Optional in-game smoke via MO2. Commit the config change in the IIAB repo.

### Phase 4 — Wrap-up

Update memory notes, tick Stage 5, commit in bgBuildChain.

### Execution outcome (2026-07-18)

All three projects migrated and deployed successfully. Manifest diffs showed no removals, no unexpected additions, and plugin files hash-identical in every dev folder — confirming that folder deploys never touch CK-owned plugins. Commits: `f521478` (libpharasyte), `cc78e5f` (pharasyte_widget_host), `9758b23` + `be4eb06` (if_it_aint_broke).

Deviations and findings worth carrying forward:

1. **`pharasyte_message_bridge` was not merely a stale path.** `pyxis_message_bridge` is intentionally native-only now, with its `MessageBridge.psc` deliberately removed. Dependents (`pharasyte_widget_host`, `if_it_aint_broke`) that still call `libpharasyte:MessageBridge` import the deployed scripts via an `import_dir` entry pointing at `...\mods\Pyxis Message Bridge - Development\Scripts\Source`. This is the intended permanent arrangement, not an interim workaround.
2. **Unmanaged mod assets break dist completeness.** `if_it_aint_broke` shipped `interface\*.swf` and `meshes\...\*.nif` that existed *only* in its MO2 dev folder — unversioned and silently absent from the first dist zip. They are now tracked in the repo and declared as package extras. General rule: anything a mod ships must be a package extra, or dist archives will omit it without warning.
3. **A pre-existing compile failure surfaced** in `GravJumpTransitSimulationQuest.psc` (uncommitted WIP calling an unimplemented `CleanupTransitPresentation()`); the call was commented out with a TODO to unblock the build. Unrelated to this work.
4. **`--file` mode defect found** — see the follow-up defect appendix below.
5. Back-out note: pre-migration configs were preserved as plain files in the session scratchpad because two of the three `project.json` files were untracked at the time (they are tracked now).

### Back-out plan (layered, cheapest first)

1. **Config revert** — `git restore .dev/project.json` in the affected project repo; legacy mode is fully intact so the old config instantly restores the old pipeline. Rebuild once on the legacy config to re-overwrite the MO2 folder with known-good output.
2. **MO2 folder restore** — delete the affected mod folder's managed subtrees and unzip the Phase 0 whole-folder backup over it.
3. **Code rollback** — consumers on legacy configs exercise no new code; `git revert` of the stage commits in bgBuildChain only if truly necessary.

**Abort criteria — stop, back out, investigate:** any plugin hash change in any MO2 folder; any unexpected top-level entry in a mod folder; a Phase 2/3 compile failure not attributable to the known message-bridge situation; any write outside the expected destinations.

## Compressed Checklist

- [x] Stage 1: Config Schema and Mode Detection
  - [x] Step 1.1: Parse `package` and `deploy` sections into `BuildConfig`
  - [x] Step 1.2: Add the `--target` CLI flag
- [x] Stage 2: Package Assembly
  - [x] Step 2.1: Redirect compile output and source mirroring into the package tree
  - [x] Step 2.2: Assemble package extras
  - [x] Step 2.3: Package plugins for dist builds
- [x] Stage 3: Deploy Targets
  - [x] Step 3.1: Implement the folder (dev) deployer
  - [x] Step 3.2: Implement the zip (dist) deployer
  - [x] Step 3.3: Wire target dispatch into `main.py`
- [x] Stage 4: Dependency Import Resolution Through the Dev Deploy Destination
  - [x] Step 4.1: Resolve imports via `deploy.dev.dest`
  - [x] Step 4.2: Amend the superset frontend plan
- [x] Stage 5: Consumer Migration
  - [x] Step 5.1: Migrate the three consumer configs
  - [x] Step 5.2: Run a full dev deploy of each migrated project
- [x] Stage 6: Validation (trimmed — most scenarios covered by unit tests and Stage 5)
  - [x] Step 6.1: Live mirror-mode deploy
- [x] Stage 7: Documentation and Checkpoints
  - [x] Step 7.1: Update project instructions
  - [x] Step 7.2: Commit checkpoints by stage
