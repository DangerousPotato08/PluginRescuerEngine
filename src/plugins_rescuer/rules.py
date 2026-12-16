"""Stage 4 fixed rewrite rules."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from plugins_rescuer.scan import Finding, scan_project
from plugins_rescuer.versioning import MinecraftVersion, parse_version

SUPPORTED_PLATFORMS = ("bukkit", "spigot", "paper")
SUPPORTED_ACTIONS = ("rename", "lookup", "metadata_edit", "flag_only")
REQUIRED_FIELDS = frozenset(
    {"id", "platforms", "from", "to", "match", "action", "result", "source", "test"}
)
_METADATA_FIELDS = frozenset(
    {"api_version", "java_version", "paper_repository", "dependency"}
)
_DEPENDENCY_FIELDS = frozenset({"group_id", "artifact_id", "version"})
_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_RANGE_RE = re.compile(r"^(?P<op><=|>=|<|>|=)\s*(?P<version>\S+)$")


@dataclass(frozen=True)
class Rule:
    id: str
    platforms: tuple[str, ...]
    from_expr: str
    from_op: str
    from_version: MinecraftVersion
    to_expr: str
    to_op: str
    to_version: MinecraftVersion
    match: str
    action: str
    result: Any
    source: str
    test: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "platforms": list(self.platforms),
            "from": self.from_expr,
            "to": self.to_expr,
            "action": self.action,
            "source": self.source,
            "test": self.test,
        }


@dataclass(frozen=True)
class RuleOutcome:
    rule_id: str
    matched: bool
    changed_files: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "matched": self.matched,
            "changed_files": list(self.changed_files),
        }


@dataclass(frozen=True)
class RuleRunResult:
    applied_rules: tuple[RuleOutcome, ...]
    findings_before: tuple[Finding, ...]
    findings_after: tuple[Finding, ...]
    commit: str | None
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "applied_rules": [item.to_dict() for item in self.applied_rules],
            "findings_before": [item.to_dict() for item in self.findings_before],
            "findings_after": [item.to_dict() for item in self.findings_after],
            "commit": self.commit,
            "notes": list(self.notes),
        }


def default_rules_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "rules"


def _parse_range(expr: str, field_name: str) -> tuple[str, MinecraftVersion]:
    if not isinstance(expr, str):
        raise ValueError(f"Rule field {field_name!r} must be a version constraint string.")
    match = _RANGE_RE.fullmatch(expr.strip())
    if not match:
        raise ValueError(
            f"Invalid {field_name!r} version constraint {expr!r}. "
            "Use one of <=, >=, <, >, = followed by a version, e.g. '<=1.12.2'."
        )
    try:
        version = parse_version(match.group("version"))
    except ValueError as exc:
        raise ValueError(f"Invalid {field_name!r} constraint {expr!r}: {exc}") from exc
    return match.group("op"), version


def _require_nonempty_string(raw: dict[str, Any], key: str, label: str) -> str:
    value = raw[key]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Rule {label}: {key!r} must be a non-empty string.")
    return value.strip()


def _validate_result(action: str, result: Any, label: str) -> Any:
    if action in {"rename", "flag_only"}:
        return _require_nonempty_string({"result": result}, "result", label)
    if not isinstance(result, dict):
        raise ValueError(f"Rule {label}: 'result' must be a mapping for action {action!r}.")
    if action == "lookup":
        allowed = frozenset({"template", "values"})
        unknown = set(result) - allowed
        missing = allowed - set(result)
        if unknown:
            raise ValueError(f"Rule {label}: unknown result fields: {sorted(unknown)}.")
        if missing:
            raise ValueError(f"Rule {label}: missing result fields: {sorted(missing)}.")
        template = _require_nonempty_string(result, "template", label)
        values = result["values"]
        if not isinstance(values, dict) or not values:
            raise ValueError(f"Rule {label}: 'result.values' must be a non-empty mapping.")
        normalized: dict[str, dict[str, str]] = {}
        for source_name, mapping in values.items():
            if not isinstance(source_name, str) or not isinstance(mapping, dict):
                raise ValueError(
                    f"Rule {label}: 'result.values' must map source names to data-value mappings."
                )
            normalized[source_name] = {}
            for data_value, target_name in mapping.items():
                key = str(data_value)
                if not re.fullmatch(r"\d+", key):
                    raise ValueError(
                        f"Rule {label}: data value {key!r} must be a non-negative integer string."
                    )
                if not isinstance(target_name, str) or not target_name:
                    raise ValueError(
                        f"Rule {label}: mapped material {target_name!r} must be a non-empty string."
                    )
                normalized[source_name][key] = target_name
        return {"template": template, "values": normalized}
    if action == "metadata_edit":
        unknown = set(result) - _METADATA_FIELDS
        missing = _METADATA_FIELDS - set(result)
        if unknown:
            raise ValueError(f"Rule {label}: unknown result fields: {sorted(unknown)}.")
        if missing:
            raise ValueError(f"Rule {label}: missing result fields: {sorted(missing)}.")
        api_version = _require_nonempty_string(result, "api_version", label)
        repository = _require_nonempty_string(result, "paper_repository", label)
        java_version = result["java_version"]
        if not isinstance(java_version, int) or isinstance(java_version, bool) or java_version < 8:
            raise ValueError(f"Rule {label}: 'java_version' must be an integer of at least 8.")
        dependency = result["dependency"]
        if not isinstance(dependency, dict):
            raise ValueError(f"Rule {label}: 'dependency' must be a mapping.")
        unknown_dep = set(dependency) - _DEPENDENCY_FIELDS
        missing_dep = _DEPENDENCY_FIELDS - set(dependency)
        if unknown_dep:
            raise ValueError(f"Rule {label}: unknown dependency fields: {sorted(unknown_dep)}.")
        if missing_dep:
            raise ValueError(f"Rule {label}: missing dependency fields: {sorted(missing_dep)}.")
        normalized_dep = {
            key: _require_nonempty_string(dependency, key, label)
            for key in sorted(_DEPENDENCY_FIELDS)
        }
        return {
            "api_version": api_version,
            "java_version": java_version,
            "paper_repository": repository,
            "dependency": normalized_dep,
        }
    raise ValueError(f"Rule {label}: unsupported action {action!r}.")


def validate_rule(raw: Any, path: Path | None = None) -> Rule:
    label = path.name if path else "<rule>"
    if not isinstance(raw, dict):
        raise ValueError(f"Rule {label}: top level must be a YAML mapping.")
    missing = REQUIRED_FIELDS - set(raw)
    unknown = set(raw) - REQUIRED_FIELDS
    if missing:
        raise ValueError(f"Rule {label}: missing required fields: {sorted(missing)}.")
    if unknown:
        raise ValueError(f"Rule {label}: unknown fields: {sorted(unknown)}.")

    rule_id = _require_nonempty_string(raw, "id", label)
    if not _ID_RE.fullmatch(rule_id):
        raise ValueError(
            f"Rule {label}: 'id' may only contain lowercase letters, digits and single hyphens."
        )
    platforms = raw["platforms"]
    if (
        not isinstance(platforms, list)
        or not platforms
        or any(not isinstance(item, str) for item in platforms)
    ):
        raise ValueError(f"Rule {label}: 'platforms' must be a non-empty list of strings.")
    unknown_platforms = [item for item in platforms if item not in SUPPORTED_PLATFORMS]
    if unknown_platforms:
        raise ValueError(
            f"Rule {label}: unsupported platforms {unknown_platforms}. "
            f"Supported: {', '.join(SUPPORTED_PLATFORMS)}."
        )

    from_op, from_version = _parse_range(raw["from"], "from")
    to_op, to_version = _parse_range(raw["to"], "to")
    match = _require_nonempty_string(raw, "match", label)
    action = _require_nonempty_string(raw, "action", label)
    if action not in SUPPORTED_ACTIONS:
        raise ValueError(
            f"Rule {label}: unsupported action {action!r}. "
            f"Supported: {', '.join(SUPPORTED_ACTIONS)}."
        )
    result = _validate_result(action, raw["result"], label)
    source = _require_nonempty_string(raw, "source", label)
    test = _require_nonempty_string(raw, "test", label)
    try:
        re.compile(match)
    except re.error as exc:
        raise ValueError(f"Rule {label}: 'match' is not a valid regular expression: {exc}") from exc

    return Rule(
        id=rule_id,
        platforms=tuple(platforms),
        from_expr=raw["from"].strip(),
        from_op=from_op,
        from_version=from_version,
        to_expr=raw["to"].strip(),
        to_op=to_op,
        to_version=to_version,
        match=match,
        action=action,
        result=result,
        source=source,
        test=test,
    )


def load_rules(rules_dir: str | Path | None = None) -> list[Rule]:
    root = Path(rules_dir).resolve() if rules_dir else default_rules_dir()
    if not root.is_dir():
        raise ValueError(f"Rules directory not found: {root}.")
    rules: list[Rule] = []
    for path in sorted(root.glob("*.yaml")):
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise ValueError(f"Invalid YAML in rule {path.name}: {exc}") from exc
        rules.append(validate_rule(raw, path))
    rules.sort(key=lambda item: (item.to_version.key, item.from_version.key, item.id))
    return rules


def _constraint_matches(op: str, expected: MinecraftVersion, actual: MinecraftVersion) -> bool:
    key = actual.key
    other = expected.key
    if op == "<=":
        return key <= other
    if op == ">=":
        return key >= other
    if op == "<":
        return key < other
    if op == ">":
        return key > other
    return key == other


def rule_applies(
    rule: Rule, source_version: str, target_version: str, platform: str
) -> bool:
    return (
        platform in rule.platforms
        and _constraint_matches(rule.from_op, rule.from_version, parse_version(source_version))
        and _constraint_matches(rule.to_op, rule.to_version, parse_version(target_version))
    )


def _iter_java_files(root: Path) -> list[Path]:
    files = []
    for path in root.rglob("*.java"):
        parts = {item.lower() for item in path.parts}
        if "target" in parts or "build" in parts or ".git" in parts or "expected_after" in parts:
            continue
        files.append(path)
    return sorted(files)


def _find_plugin_yml(root: Path) -> Path | None:
    candidates = [
        root / "src" / "main" / "resources" / "plugin.yml",
        root / "plugin.yml",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _target_files(root: Path, rule: Rule) -> list[Path]:
    if rule.action == "metadata_edit":
        files = [path for path in (_find_plugin_yml(root), root / "pom.xml") if path]
        return files
    return _iter_java_files(root)


def _apply_rename(text: str, rule: Rule) -> tuple[str, int]:
    pattern = re.compile(rule.match)
    replacement = str(rule.result)
    return pattern.subn(lambda _match: replacement, text)


def _apply_lookup(text: str, rule: Rule) -> tuple[str, int]:
    pattern = re.compile(rule.match)
    template = rule.result["template"]
    values = rule.result["values"]
    count = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal count
        groups = match.groupdict()
        source = groups.get("material", "")
        data = str(groups.get("data", ""))
        mapped = values.get(source, {}).get(data)
        if not mapped:
            return match.group(0)
        count += 1
        fields = dict(groups)
        fields["mapped"] = mapped
        return template.format(**fields)

    return pattern.sub(replace, text), count


def _apply_flag_only(text: str, rule: Rule) -> tuple[str, int]:
    pattern = re.compile(rule.match)
    marker = f"// PluginsRescuer flag: {rule.id}: {rule.result}"
    lines = text.splitlines(keepends=True)
    output: list[str] = []
    count = 0
    for line in lines:
        if "// PluginsRescuer flag:" in line:
            output.append(line)
            continue
        if pattern.search(line):
            indent = line[: len(line) - len(line.lstrip())]
            prefixed_marker = f"{indent}{marker}\n"
            if output and output[-1] == prefixed_marker:
                output.append(line)
                continue
            output.append(prefixed_marker)
            count += 1
        output.append(line)
    return "".join(output), count


def _edit_plugin_yml(text: str, api_version: str) -> str:
    lines = text.splitlines()
    replacement = f"api-version: '{api_version}'"
    for index, line in enumerate(lines):
        if re.match(r"^\s*api-version\s*:", line):
            lines[index] = replacement
            break
    else:
        insertion = len(lines)
        for index, line in enumerate(lines):
            if line.startswith("main:"):
                insertion = index + 1
                break
        lines.insert(insertion, replacement)
    return "\n".join(lines) + ("\n" if text.endswith("\n") else "")


def _edit_pom(text: str, result: dict[str, Any]) -> str:
    version = str(result["java_version"])
    text = re.sub(
        r"(<maven\.compiler\.source>)[^<]*(</maven\.compiler\.source>)",
        lambda match: f"{match.group(1)}{version}{match.group(2)}",
        text,
    )
    text = re.sub(
        r"(<maven\.compiler\.target>)[^<]*(</maven\.compiler\.target>)",
        lambda match: f"{match.group(1)}{version}{match.group(2)}",
        text,
    )

    dependency = result["dependency"]
    repository_block = (
        "  <repositories>\n"
        "    <repository>\n"
        "      <id>papermc</id>\n"
        f"      <url>{result['paper_repository']}</url>\n"
        "    </repository>\n"
        "  </repositories>"
    )
    text, repo_count = re.subn(
        r"  <repositories>.*?</repositories>", repository_block, text, flags=re.DOTALL
    )
    if repo_count == 0:
        text = text.replace("  <dependencies>", f"{repository_block}\n  <dependencies>", 1)

    dependency_block = (
        "    <dependency>\n"
        f"      <groupId>{dependency['group_id']}</groupId>\n"
        f"      <artifactId>{dependency['artifact_id']}</artifactId>\n"
        f"      <version>{dependency['version']}</version>\n"
        "      <scope>provided</scope>\n"
        "    </dependency>"
    )
    pattern = re.compile(r"    <dependency>.*?    </dependency>", re.DOTALL)
    pieces: list[str] = []
    last = 0
    replaced = False
    for match in pattern.finditer(text):
        block = match.group(0)
        if "spigot-api" in block or "paper-api" in block:
            pieces.append(text[last : match.start()])
            pieces.append(dependency_block)
            last = match.end()
            replaced = True
    pieces.append(text[last:])
    text = "".join(pieces)
    if not replaced:
        text = text.replace("  </dependencies>", f"{dependency_block}\n  </dependencies>", 1)
    return text


def apply_rule_to_text(text: str, rule: Rule) -> tuple[str, int]:
    if rule.action == "rename":
        return _apply_rename(text, rule)
    if rule.action == "lookup":
        return _apply_lookup(text, rule)
    if rule.action == "flag_only":
        return _apply_flag_only(text, rule)
    raise ValueError(f"Rule {rule.id}: metadata edits are applied to files, not raw text.")


def apply_rule_to_project(root: Path, rule: Rule) -> tuple[list[str], list[str]]:
    changed: list[str] = []
    notes: list[str] = []
    for path in _target_files(root, rule):
        source = path.read_text(encoding="utf-8-sig")
        if rule.action == "metadata_edit":
            if path.name == "plugin.yml":
                updated = _edit_plugin_yml(source, rule.result["api_version"])
            elif path.name == "pom.xml":
                updated = _edit_pom(source, rule.result)
            else:
                updated = source
        else:
            updated, count = apply_rule_to_text(source, rule)
            if count:
                notes.append(f"{rule.id}: {count} match(es) in {path.relative_to(root).as_posix()}")
        if updated != source:
            path.write_text(updated, encoding="utf-8")
            changed.append(path.relative_to(root).as_posix())
    return changed, notes


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "git",
            "-c",
            "user.name=Plugins Rescuer",
            "-c",
            "user.email=plugins-rescuer@example.invalid",
            *args,
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def commit_rules(project_dir: str | Path, message: str = "rules: apply fixed rewrite rules") -> str:
    root = Path(project_dir).resolve()
    add = _git(root, "add", "-A")
    if add.returncode != 0:
        raise RuntimeError(f"git add failed: {(add.stderr or add.stdout).strip()}")
    commit = _git(root, "commit", "--allow-empty", "-m", message)
    if commit.returncode != 0:
        raise RuntimeError(f"git commit failed: {(commit.stderr or commit.stdout).strip()}")
    head = _git(root, "rev-parse", "HEAD")
    if head.returncode != 0:
        raise RuntimeError(f"git rev-parse failed: {(head.stderr or head.stdout).strip()}")
    return head.stdout.strip()


def apply_rules(
    project_dir: str | Path,
    *,
    source_version: str,
    target_version: str,
    platform: str,
    rules_dir: str | Path | None = None,
    commit: bool = True,
) -> RuleRunResult:
    root = Path(project_dir).resolve()
    rules = load_rules(rules_dir)
    before = scan_project(root)
    outcomes: list[RuleOutcome] = []
    notes: list[str] = []
    for rule in rules:
        if not rule_applies(rule, source_version, target_version, platform):
            continue
        changed, rule_notes = apply_rule_to_project(root, rule)
        notes.extend(rule_notes)
        outcomes.append(RuleOutcome(rule.id, True, tuple(changed)))
    after = scan_project(root)
    commit_hash = commit_rules(root) if commit else None
    return RuleRunResult(tuple(outcomes), tuple(before), tuple(after), commit_hash, tuple(notes))
