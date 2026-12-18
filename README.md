# Plugins Rescuer Engine

**Upgrade abandoned Minecraft server plugins to newer Minecraft versions, and get an honest report of what could and could not be fixed.**

![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![Output: Paper](https://img.shields.io/badge/output-Paper-green)
![Source: 1.12.2+](https://img.shields.io/badge/source-1.12.2%2B-orange)

Plugins Rescuer Engine takes the source code of an old Bukkit, Spigot or Paper plugin and converts it so it runs on a newer Minecraft server. Fixed rewrite rules do the predictable work, a compiler checks every change, an AI model handles what is left under strict limits, and a real test server confirms the plugin loads. Every run ends with a report that says what was fixed by a rule, what was fixed by the AI, and what still needs a person.

## Contents

- [Features](#features)
- [Supported versions](#supported-versions)
- [Installation](#installation)
- [Usage](#usage)
- [How it works](#how-it-works)
- [What it detects and fixes](#what-it-detects-and-fixes)
- [Success levels](#success-levels)
- [The report](#the-report)
- [Rules](#rules)
- [Tech stack](#tech-stack)
- [Project structure](#project-structure)
- [Testing](#testing)
- [Limitations](#limitations)
- [Safety and licensing](#safety-and-licensing)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [Licence](#licence)

## Features

- Converts a plugin from any Minecraft version 1.12.2 or newer to any later version that Paper has an API for.
- Accepts Bukkit, Spigot and Paper plugins as input.
- Works in stages with a Git commit after each one, so every change can be inspected or undone.
- Never modifies your original project.
- Uses fixed, tested rules first, and the AI only for what the rules cannot fix.
- Limits the AI by attempts per file and a total cost, and keeps a patch only if it reduces the compile errors.
- Builds and tests inside containers, so unknown build scripts never run on your machine.
- Starts a headless Paper server to check that the plugin really loads and its commands run.
- Reports honestly: it never claims more than its tests proved.

## Supported versions

| | Supported |
| --- | --- |
| Source version (`--from`) | Minecraft 1.12.2 or newer |
| Target version (`--to`) | Any later version that Paper has an API for |
| Input platforms | Bukkit, Spigot, Paper |
| Output platform | Paper |
| Input format | Source project (Maven or Gradle). Compiled jars are not supported yet. |

Minecraft changed to year-based version numbers in 2026 (26.1, 26.1.2, and so on). The tool understands both the old (1.12.2) and the new numbering.

### Tested version pairs

The tool accepts any valid pair, but only pairs that the test suite covers are promised to work.

| From | To | Status |
| --- | --- | --- |
| 1.12.2 | 26.1.2 | TODO: tested / partly tested |
| TODO | TODO | TODO |

For any other pair, the tool runs the same pipeline and the report labels each version step in the range as **tested**, **partly tested** or **untested**, so you know how much to trust the result.

## Installation

Requirements:

- Python 3.11 or newer
- Docker
- Git
- An AI model API key for the fix loop (optional: the rules, build and server-test stages work without it)

You do not need Java on your machine. Builds and test servers run in containers that carry the right Java version for each Minecraft version.

```bash
git clone https://github.com/TODO-your-username/plugins-rescuer-engine.git
cd plugins-rescuer-engine
pip install -e .
plugins-rescuer --help
```

TODO: add the commands to pull or build the container images, and how to set the AI API key.

## Usage

```bash
plugins-rescuer --platform spigot --from 1.12.2 --to 26.1.2 ./my-plugin
```

| Option | Meaning |
| --- | --- |
| `--platform` | The platform the plugin was written for: `bukkit`, `spigot` or `paper` |
| `--from` | The Minecraft version the plugin was written for (1.12.2 or newer) |
| `--to` | The version to convert it to (newer than `--from`, with a Paper API) |
| `./my-plugin` | The plugin's source project |

The tool also reads `plugin.yml` and the code to check your choices, and warns you if they disagree. It rejects a source below 1.12.2, a target that is not newer than the source, and a target with no Paper API.

Exit codes:

| Code | Meaning |
| --- | --- |
| `0` | Full success: level 4 was proved and no finding is `Flagged` or `Unsupported` |
| `1` | Partial success: the pipeline proved some progress but not full success |
| `2` | Failure: a build or server test failed, or no evidence-backed progress was made |

TODO: list any other options that exist in the finished tool (cost limit, attempts per file, output folder, offline mode).

### Output

Each run creates a folder and leaves your original untouched:

```text
runs/<run-id>/
  original/        untouched copy of your plugin
  work/            Git repository with one commit per stage
   findings.json       scanner findings and per-finding outcomes
   report.json         the same report for other tools
   report.md           the human-readable report
   human_checklist.md  unchecked level-5 verification items
   changes.diff        unified diffs from the rules and accepted AI patches
   test-server/        the Paper jar, world and logs from the server test

```

The converted project and its built jar are in `work/`.

## How it works

```mermaid
flowchart TD
  A[Plugin source] --> B[0 Intake]
  B --> C[1 Baseline build]
  C --> D[2 Scan]
  D --> E[3 Apply rules]
  E --> F[4 Build on target]
  F -->|compile errors| G[5 AI fix loop]
  G --> F
  F -->|compiles| H[6 Server test]
  H --> I[7 Report]
```

1. **Intake.** Copies the project, detects Maven or Gradle, reads `plugin.yml` (main class, `api-version`, dependencies, commands, permissions), and detects the platform and source version from the imports and the API dependency. Warns if they disagree with your options.
2. **Baseline.** Builds the original in a container using the Java version of its era. This proves the starting point works and records what the plugin should do. The tool also plans the upgrade as a list of version steps between `--from` and `--to`.
3. **Scan.** Parses the Java code and lists every known breakage with its file, line, category and severity.
4. **Rules.** Applies the YAML rewrite rules whose version range lies inside the requested range, in release order, then commits.
5. **Build.** Compiles against the target Paper API with the right Java toolchain. The compiler checks every call against the real API, so an invented method fails here.
6. **AI fix loop.** For each file with errors, sends the AI the errors, the surrounding code and the matching API differences, and requires a small patch. The tool rebuilds after each patch and keeps it only if the total error count drops. It allows at most three attempts per file, stops at a cost limit, rejects patches that touch files with no errors, and logs every patch as AI-made.
7. **Server test.** Downloads the target Paper server, starts it headless in a container with a flat world and a timeout, checks that the plugin is enabled with no plugin exceptions, and runs each command from `plugin.yml` through the console.
8. **Report.** Writes the findings, diffs, cost, coverage and highest success level reached.

### Version steps

The upgrade from version A to version B is a list of steps between them. For each step the tool compares the two published API jars to find removed and changed symbols, and chains the results. Rules and API differences are tagged with the versions they cover.

The likely hard breakpoints on the way are 1.13 (item and block renaming), 1.17 and later (internals and Java changes), 1.20.5 (Mojang-mapped server), 1.21.4 (the Paper hard fork), and 26.1 (unobfuscated server and new version numbers).

## What it detects and fixes

| Category | Example | Handling |
| --- | --- | --- |
| Server internals | `net.minecraft.server`, `v1_12_R1` packages, obfuscated names | Rule or AI fix where an equivalent exists, otherwise flagged |
| Legacy items | Old `Material` names and numeric item data from before 1.13 | Lookup-table rule |
| Removed or deprecated API | Methods that no longer exist | API difference lookup, then AI fix |
| Version parsing | Code that assumes versions start with `1.` | Rewritten rule |
| Build and metadata | `api-version`, Java target, API dependency, repositories | Metadata rewrite rule |
| File paths | World folders that moved in 26.1 | Path rule or flagged |

Anything the tool cannot fix safely is flagged in the code and listed in the report instead of being guessed.

## Success levels

The report states the highest level the tests actually proved. A successful compile alone is never called success.

| Level | Meaning | How it is checked |
| --- | --- | --- |
| 1 | Compiles | The build passes |
| 2 | Scan clean | No error-level findings remain |
| 3 | Loads | A real server enables the plugin with no plugin exceptions |
| 4 | Commands run | Every command in `plugin.yml` runs without an exception |
| 5 | Human-verified | A generated checklist is completed by a person |

Levels 1 to 4 are automatic. Level 5 always needs you.

## The report

`report.md` lists every finding with one of four outcomes:

- **Fixed by a rule:** deterministic and repeatable.
- **Fixed by the AI:** a patch was accepted for that file and the final target build passed, so review it.
- **Flagged:** needs a person; marked with a comment in the code.
- **Unsupported:** the tool cannot handle it.

Each finding also records the evidence used to choose its outcome. The tool does not claim a line-by-line AI fix without build proof.

It also shows the diffs, the AI cost, the success level reached, and the coverage (tested, partly tested or untested) of each version step in your range. `human_checklist.md` lists the checks a person must complete before level 5; the tool never marks level 5 automatically.

Illustrative format of a report summary:

```text
Plugin: ExamplePlugin    Platform: spigot    1.12.2 -> 26.1.2
Success level reached: 3 (loads)

Findings: 7
  Fixed by a rule:   4
  Fixed by the AI:   2
  Flagged:           1   (server internals with no equivalent)
  Unsupported:       0

Coverage: 1.12.2 -> 26.1.2 tested
```

## Rules

Each rule is a YAML file that names the versions it applies to, what it matches, what it changes, and the test fixture that proves it. This example only shows the format; the real constructor and enum names are checked against the API jars.

```yaml
id: legacy-wool-data
platforms: [bukkit, spigot, paper]
from: '<=1.12.2'
to: '>=1.13'
match: new ItemStack(Material.WOOL, n, (short) 14)
action: replace-with-lookup   # data value 14 -> RED_WOOL
result: new ItemStack(Material.RED_WOOL, n)
source: the 1.13 flattening change
test: fixtures/legacy-wool-data
```

Rule actions:

- **rename:** change a type, method or field name.
- **lookup:** replace a pattern using a mapping table.
- **metadata edit:** change `plugin.yml` or the build file.
- **flag-only:** add a comment and a report entry without changing code.

Rules are checked against a schema, must be safe to run twice, and may only change files they match.

## Tech stack

| Part | Technology |
| --- | --- |
| Main program and command line | Python 3.11+ |
| Java code scanning | TODO: JavaParser or tree-sitter |
| API difference analysis | TODO: japicmp or an ASM script |
| Builds | Maven (TODO: Gradle) |
| Isolation | Docker, with JDK images for Java 8, 17, 21 and 25 |
| Test server | PaperMC |
| AI fix loop | TODO: model and provider |
| Rules | YAML |
| Tests and linting | pytest, ruff |
| Version control | Git |

The core logic lives in a Python library, and the command line is a thin wrapper around one function, `run_job(options)`. That makes it possible to add a web interface later without rewriting anything.

## Project structure

```text
src/plugins_rescuer/   library code (intake, scan, rules, build, agent loop, server test, report)
rules/                 YAML rule files
data/                  version data file (every release, order, minimum Java, Paper API availability)
tests/                 unit and end-to-end tests
tests/fixtures/        small test plugins with expected findings
scripts/               helper scripts, including the environment check
STAGE_LOG.md           what was built and verified at each stage
Makefile               check, test and lint commands
```

## Testing

```bash
make check    # linter plus every test from every stage
make test     # tests only
make lint     # linter only
```

The project was built in ten stages, and each stage ended with a full run of all tests from all earlier stages before the next one started. Tests that need a real AI model are marked as integration tests and run by hand; everything else uses a fake AI client and needs no internet.

Test plugins in `tests/fixtures/`:

- **A:** one command and one listener, no breakages.
- **B:** uses old `Material` names and item data values.
- **C:** uses server internals and splits the version string on dots.

TODO: add the number of tests and the real plugins the tool was verified on.

## Limitations

- It cannot fix logic that depends on server internals with no equivalent in the new version.
- It cannot detect reflection that builds class names from strings.
- It cannot judge changed behaviour, such as an event firing differently, because a compile cannot see it.
- Item and config data saved by old versions is flagged, not migrated.
- Plugins that depend on other abandoned plugins are not supported.
- Paper is the only output platform, and plugins that use Paper-only API may not run on Spigot.
- Only the pairs listed under "Tested version pairs" are promised to work.
- Input must be source code. Compiled jars are not supported yet.
- A converted plugin at level 4 can still behave differently from the original. Play-test it before using it on a live server.

## Safety and licensing

**Safety.** Building an unknown plugin runs its build scripts, which can run arbitrary code. Every build and test server runs inside a container with only the workspace mounted. Do not run a plugin's build directly on a machine you care about.

**Licensing.** Many plugins are all rights reserved. Converting a plugin for your own server is different from redistributing the converted result. Check the original licence and ask the author before you share a converted plugin. This tool and its rules are separate from the plugins it converts, and the tool does not publish or host anything.

## Roadmap

- Gradle support, if not already complete
- Rewrites through OpenRewrite recipes
- Compiled jar input through decompiling
- Spigot as an output target
- A web interface that calls the same library

## Contributing

The most useful contribution is a new rule with a test fixture. A good rule names the exact versions it applies to, links its source, and comes with a before-and-after fixture that compiles. Open an issue first for larger changes.

Please do not attach other people's plugins to issues unless their licence allows it.

## Licence

The licence covers this tool, never the plugins it converts.
