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
  - Stages 5 through 10 are not implemented yet.
