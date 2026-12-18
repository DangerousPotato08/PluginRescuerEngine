# Stage Log

## Stage 0 - Skeleton and environment

- Tag: `stage-0-pass` (`ddd9033`)
- Built: repository layout, Makefile, CLI, version parser, version data file, `run_job`, and `scripts/check_env`.
- Known gap: no contemporaneous log entry was found; this line was backfilled from the git tag and current tests.

## Stage 1 - Fixture plugins and intake

- Tag: `stage-1-pass` (`a1b1e6b`)
- Built: fixture plugins A, B and C, golden intake files, work-copy creation, build-system detection, `plugin.yml` parsing, platform/version detection and mismatch warnings.
- Known gap: no contemporaneous log entry was found; this line was backfilled from the git tag and current tests.

## Stage 2 - Baseline build in a container

- Tag: `stage-2-pass` (`2b45d50`)
- Built: Maven baseline build in Docker with per-version Java images, captured logs, jar discovery and timeout handling.
- Known gap: no contemporaneous log entry was found; this line was backfilled from the git tag and current tests.

## Stage 3 - Scanner

- Tag: `stage-3-pass` (`6a0dc63`)
- Built: Java source scanner, findings JSON helper, golden findings fixtures and deterministic scan tests.
- Known gap: no contemporaneous log entry was found; this line was backfilled from the git tag and current tests.

## Stage 4 - Rules engine and first rules

- Tag: `stage-4-pass` (this commit).
- Decisions confirmed before implementation:
  - Install PyYAML as the YAML parser.
  - Use the fixture-proven legacy Material/data-value pairs only: `WOOL` data `14` to `RED_WOOL`, and `INK_SACK` data `1` to `RED_DYE`.
  - Rewrite version-string parsing to `Bukkit.getMinecraftVersion()`.
  - Set docs-based target metadata for 26.1.2: `api-version: '26.1.2'`, Java 25, `io.papermc.paper:paper-api:[26.1.2.build,)`, and the Paper Maven repository.
  - Use a strict rule schema.
  - Rewrite Maven `pom.xml` only; Gradle remains for a later stage.
  - Use README-style range constraints such as `from: '<=1.12.2'` and `to: '>=1.13'`.
  - Keep top-level `rules/` and one Git commit per stage.
- Built:
  - `src/plugins_rescuer/rules.py` with strict schema validation, range matching, and four actions: `rename`, `lookup`, `metadata_edit`, and `flag_only`.
  - Four rules in `rules/`: legacy material/data lookup, version-string rewriting, server-internals flagging, and 26.1.2 metadata editing.
  - `apply_rules()` integration in `run_job()`, scan-before and scan-after findings in the report, and a `rules: apply fixed rewrite rules` commit in the work copy.
  - Before-and-after expected files for each rule under the fixture directories.
- Tests added:
  - All shipped rules validate.
  - Every rule has a before-and-after fixture test.
  - Applying each Java rule twice makes no second change.
  - Applying the metadata rule twice makes no second change.
  - Only files with matches are modified.
  - Invalid rule files are rejected with clear messages.
  - Rescan after rules reports fewer findings.
  - The rules stage creates a Git commit.
  - Rules apply only inside the requested version/platform range.
- Test results:
  - `python -m ruff check .`: all checks passed.
  - `python -m pytest -q`: 65 passed.
  - `python scripts\smoke.py`: `smoke ok: rules_complete`.
  - `cmd /c make_check.cmd`: `make check: OK`.
- Known gaps:
  - `make` is not installed on this Windows machine, so `make_check.cmd` is the local equivalent.
  - Docker tests need a running daemon and can take several minutes on a first Maven dependency resolution.
  - Only the two fixture-proven legacy Material/data mappings are covered; the full 1.13 flattening table is still TODO.
  - Server internals are flagged, not rewritten.
  - Metadata rewriting is Maven-only and pinned to the tested 26.1.2 target.
  - Stages 6 through 10 were not implemented at the end of Stage 4.

## Stage 5 - Target build against Paper API

- Tag: `stage-5-pass` (`b958bfe`).
- Decisions confirmed before implementation:
  - Read the Paper API dependency version from the converted `pom.xml` written by Stage 4, not from a hard-coded constant.
  - Use a named Docker Maven cache volume mounted at `/root/.m2/repository`; volume name: `plugins-rescuer-maven-cache`.
  - Use a Java 25 Maven image. The first approved tag `maven:3.9.9-eclipse-temurin-25` did not exist; Docker Hub verification led to the approved replacement `maven:3.10.2-eclipse-temurin-25`.
  - Parse Maven text output and turn `[ERROR] file:[line,column] message` lines into structured compiler errors.
  - Maven only; Gradle remains for a later stage.
  - `run_job()` runs the target build by default and stops with status `target_build_failed` when it fails.
- Built:
  - `paper_api_dependency_from_pom()` resolves `io.papermc.paper:paper-api` from the converted `pom.xml` and rejects missing or mismatched versions with a clear error.
  - `ensure_maven_cache()` creates and reuses `plugins-rescuer-maven-cache` for all Docker Maven builds.
  - `build_target_with_paper()` builds with `maven:3.10.2-eclipse-temurin-25`, captures `target-build.log`, and attaches structured errors.
  - `CompileError` records `file`, `line`, `column`, and `message`; `BuildResult.to_dict()` includes `errors`.
  - `run_job()` adds a `target_build` report field and statuses `target_build_complete` or `target_build_failed`.
- Tests added:
  - Paper API dependency resolution from the rewritten `pom.xml`.
  - Missing dependency and version mismatch produce clear errors.
  - Maven `[ERROR]` lines become structured compiler errors and duplicates are ignored.
  - Fixture A compiles against Paper API after rules.
  - A deliberately broken fixture produces errors with the correct file and line.
  - Fixture C fails with an error pointing at the `net.minecraft.server` internals import.
- Test results:
  - `python -m ruff check .`: all checks passed.
  - `python -m pytest -q`: 72 passed.
  - `python scripts\smoke.py`: `smoke ok: target_build_complete`.
  - `cmd /c make_check.cmd`: `make check: OK`.
- Known gaps:
  - The first Java 25 build can exceed the 600-second timeout while pulling the image and downloading dependencies; the named cache volume avoids repeating that cost.
  - Gradle target builds are not supported yet.
  - Other Paper API versions and Gradle projects need dedicated tests.
  - Server internals are still flagged, not rewritten.
  - Stages 7 through 10 were not implemented at the end of Stage 5.

## Stage 6 - API differences and version steps

- Tag: `stage-6-pass` (`d188263`).
- Decisions confirmed before implementation:
  - Implement API differences lookup, not the AI fix loop.
  - Use a curated local `api_differences.json`; no network calls and no new dependencies.
  - Expose notes through findings and the report only; Stage 6 does not modify the work-copy source.
  - Build the version-step plan from Paper API releases only.
  - Include the Stage 5 tag-line documentation fix in this stage's commit.
- Built:
  - `src/plugins_rescuer/data/api_differences.json` with four curated, fixture-proven differences: legacy material/data flattening, version-string parsing, versioned server internals, and 26.1.2 Paper metadata.
  - `src/plugins_rescuer/api_diff.py` with strict data validation, version-step planning, step coverage labels, and note attachment.
  - `run_job()` now has `run_api_diff`, a `version_steps` report field, an `api_diff` report field, and status `api_diff_complete`.
  - `findings_before` and `findings` now carry an `api_differences` list while the raw Stage 4 `rules` findings remain unchanged.
- Tests added:
  - Shipped API difference data validates.
  - Invalid categories are rejected with a clear error.
  - Version steps skip Paper-less 1.16 but include 1.16.1 and the requested target.
  - Step coverage is labelled `tested`, `partly tested` or `untested`.
  - Material findings receive the flattening note.
  - Internals findings receive the versioned-internals note.
  - API difference analysis does not modify source files.
  - API difference stage can be skipped with `run_api_diff=False`.
- Test results:
  - `python -m ruff check .`: all checks passed.
  - `python -m pytest -q`: 80 passed.
  - `python scripts\smoke.py`: `smoke ok: target_build_complete`.
  - `cmd /c make_check.cmd`: `make check: OK`.
- Known gaps:
  - The curated data is a small tested set, not a complete API compatibility database.
  - No Paper API jars are downloaded or compared.
  - The 26.1.2 metadata note has no scanner finding to attach to yet.
  - The AI loop, server test and report stages are not implemented yet.

## Stage 7 - AI fix loop

- Tag: `stage-7-pass` (`f1e3f69`).
- Decisions confirmed before implementation:
  - Build the AI fix loop with a mock/fake client only; no real provider, no API keys, no network calls, no new dependencies.
  - Use unified diffs as the patch format.
  - Default limits: 3 attempts per file, $1.00 total cost cap.
  - Apply patches with `git apply`; reject empty/no-hunk/disallowed-file patches.
  - Commit each accepted AI patch in the work copy.
  - Store AI attempt logs in the report and in `.plugins_rescuer_logs/ai-patches.jsonl`.
  - Run the AI loop only when `run_ai_loop=True` and an `ai_client` is provided.
  - Include the Stage 6 tag-line doc fix in this stage.
- Built:
  - `src/plugins_rescuer/ai_loop.py` with `AiClient`/`AiSuggestion` interfaces, diff validation, `git apply`, revert-on-no-improvement, cost/attempt limits, and per-attempt JSONL logging.
  - `run_job()` options for `run_ai_loop`, `ai_client`, `ai_max_attempts_per_file`, and `ai_max_total_cost_usd`.
  - Pipeline integration: after a failed target build with structured errors, the loop can try file-scoped patches, rebuild, keep only improvements, and report the final build.
- Tests added:
  - Good patch is applied, rebuild passes, cost is counted, and an `ai:` commit is created.
  - Patch touching a disallowed file is rejected.
  - Patch with no improvement is reverted and attempts stop at the per-file limit.
  - Cost limit stops the loop before overspending.
  - No errors means the loop does nothing.
- Test results:
  - `python -m ruff check .`: all checks passed.
  - `python -m pytest -q`: 85 passed.
  - `python scripts\smoke.py`: `smoke ok: target_build_complete`.
  - `cmd /c make_check.cmd`: `make check: OK`.
- Known gaps:
  - No real AI provider/model is wired up yet; only the mockable interface exists.
  - The loop is not exposed as a CLI flag yet.
  - Patches are limited to files named by compiler errors and validated as unified diffs.
  - Server test and report stages are not implemented yet.

## Stage 8 - Server test

- Tag: `stage-8-pass` (code present; tag not created in this workspace).
- Decisions confirmed before implementation:
  - Resolve real Paper server jars via the official Fill v3 downloads API, with an injectable fetcher so unit tests stay offline.
  - Prove the harness with a tiny fake server jar compiled by javac inside Docker; no real Paper required in the normal test suite.
  - Generate the fake server jar during Docker tests; no binary fixture is committed.
  - Send console commands as plain command names from plugin.yml (no leading slash).
  - Add `run_server_test` (default False) so smoke/pipeline tests stay fast; real Paper is a marked manual integration test.
  - Record success levels from evidence: 1 after target build, 2 after clean scan, 3 when plugin enables with no plugin exceptions, 4 when all declared commands run cleanly.
  - Add a marked real-Paper integration test for the open `api-version` question; do not claim an answer until it is actually run.
  - Include the Stage 7 tag-line documentation fix in this stage.
- Built:
  - `src/plugins_rescuer/server_test.py` with `resolve_paper_server_download`, `ensure_paper_server_jar`, `download_file`, `parse_server_log`, and `run_server_test`.
  - Docker server harness mounts only the work directory, writes `eula.txt` and offline flat-world `server.properties`, copies the server jar and built plugin jar, sends console commands after the server `Done` line, uses stdin `stop`, and falls back to Docker stop/kill on timeout/hang.
  - `run_job()` new options: `run_server_test`, `server_jar_path`, `paper_cache_dir`, `server_test_timeout_seconds`; report now includes `server_test` and evidence-based `levels_reached`.
  - Marked integration test that resolves/downloads real Paper 26.1.2 and checks fixture A at levels 3 and 4.
- Tests added:
  - Fill v3 resolver selects the first STABLE `server:default` download and reports clear errors when none exists.
  - Log parser detects enabled plugin, plugin exceptions, and command failures.
  - Docker fake-server tests: good plugin reaches levels 3 and 4; `onEnable` exception stays below level 3; command failure gets level 3 but not 4; timeout kills server and leaves no container.
  - Pipeline report exposes `server_test`, `levels_reached`, and skips cleanly when Docker is unavailable.
  - `paper_integration` pytest marker registered in `pyproject.toml` (deselected by default).
- Test results:
  - `python -m ruff check .`: all checks passed.
  - `python -m pytest -q --tb=no`: 97 passed, 1 deselected (Docker available; real Paper integration deselected).
  - `python -m pytest -m paper_integration tests/test_server_test_paper_integration.py -q`: 1 passed.
  - `python scripts\smoke.py`: `smoke ok: target_build_complete`.
- Evidence (real Paper 26.1.2, fixture A, no `api-version` in plugin.yml):
  - Plugin loaded/enabled cleanly and `hello` command ran (`Hello!`), then server stopped cleanly.
  - This answers the open question for this tested case: Paper 26.1.2 loaded the plugin without `api-version` and it reached levels 3 and 4.
- Known gaps:
  - The fake server proves the harness and log parsing, not real plugin behavior beyond tested cases.
  - Only Maven-built plugin jars are wired into `run_job()`'s server test so far; Gradle remains out of scope in earlier stages.
  - Real Paper tests are excluded from default runs (Docker + internet required).

## Stage 9 - Report

- Tag: `stage-9-pass` (code present; tag not created in this workspace).
- Built:
  - `src/plugins_rescuer/report.py` with `summarize_report`, `render_report_markdown`, `render_changes_diff`, `render_human_checklist`, `collect_report_diffs`, `write_report_files`, and `exit_code_for_report`.
  - `run_job()` now writes `findings.json`, `report.json`, `report.md`, `human_checklist.md`, and `changes.diff` by default; `run_report` and `report_dir` control this.
  - Report summary includes outcome counts, highest evidence-backed success level, AI cost, version-step coverage, notes, and finding details.
  - Finding details carry per-finding provenance. AI fixes are claimed only when an accepted patch touched the file and the final target build passed.
  - `changes.diff` collects the rules commit patch with `git show` and accepted AI patches from the loop.
  - `human_checklist.md` contains unchecked items and states that level 5 is never marked automatically.
  - CLI exit codes: `0` only at level 4 with no `Flagged`/`Unsupported` findings, `1` for partial success, `2` for failure or no evidence-backed progress.
- Tests added:
  - Report outcome counts and highest level are derived from evidence.
  - Report files are created with a Markdown summary and JSON payloads.
  - Golden end-to-end report payloads for fixtures A/B/C cover outcomes, coverage, per-finding provenance, diffs and report files.
  - Untested version hops are labelled `untested`.
  - AI provenance is rejected without an accepted patch and passing build.
  - Diff collection and rendering include both rules and AI patches.
  - Exit codes distinguish success, partial success, failure and no progress.
- Test results:
  - `python -m ruff check .`: all checks passed.
  - `python -m pytest -q --tb=short`: 105 passed, 1 deselected.
  - `python -m pytest -m paper_integration tests/test_server_test_paper_integration.py -q`: 1 passed.
  - `python scripts\smoke.py`: `smoke ok: target_build_complete`.
- Known gaps:
  - Level 5 still requires a person to complete the generated checklist; the tool never claims it automatically.
  - AI provenance is file-level and build-backed, not a line-by-line proof of intent.
