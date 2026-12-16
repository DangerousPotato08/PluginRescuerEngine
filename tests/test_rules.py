import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

from plugins_rescuer.rules import (
    apply_rule_to_project,
    apply_rule_to_text,
    apply_rules,
    load_rules,
    rule_applies,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
JAVA_RULES = [
    (
        "legacy-material-data",
        "fixture_b_materials",
        "src/main/java/com/example/materials/MaterialsPlugin.java",
        "legacy-material-data.java",
    ),
    (
        "version-string-parsing",
        "fixture_c_internals",
        "src/main/java/com/example/internals/InternalsPlugin.java",
        "version-string-parsing.java",
    ),
    (
        "server-internals-flag",
        "fixture_c_internals",
        "src/main/java/com/example/internals/InternalsPlugin.java",
        "server-internals-flag.java",
    ),
]


def _copy_fixture(name: str, tmp_path: Path) -> Path:
    destination = tmp_path / name
    shutil.copytree(FIXTURES / name, destination)
    return destination


def _rule(rule_id: str):
    return next(item for item in load_rules() if item.id == rule_id)


def _hash_tree(root: Path) -> dict[str, str]:
    result = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or ".git" in path.parts:
            continue
        relative = path.relative_to(root).as_posix()
        result[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def _init_git(root: Path) -> None:
    subprocess.run(["git", "init"], cwd=root, capture_output=True, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, capture_output=True, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Stage 4 Test",
            "-c",
            "user.email=stage4@example.invalid",
            "commit",
            "-m",
            "initial",
        ],
        cwd=root,
        capture_output=True,
        check=True,
    )


def test_all_shipped_rules_validate() -> None:
    rules = load_rules()
    assert {item.id for item in rules} == {
        "legacy-material-data",
        "server-internals-flag",
        "target-metadata-26-1-2",
        "version-string-parsing",
    }


@pytest.mark.parametrize("rule_id,fixture_name,java_rel,expected_name", JAVA_RULES)
def test_java_rule_before_after(rule_id, fixture_name, java_rel, expected_name, tmp_path) -> None:
    root = _copy_fixture(fixture_name, tmp_path)
    rule = _rule(rule_id)
    path = root / java_rel
    source = path.read_text(encoding="utf-8-sig")
    updated, count = apply_rule_to_text(source, rule)
    expected = (root / "expected_after" / expected_name).read_text(encoding="utf-8")
    assert count >= 1
    assert updated == expected


def test_metadata_rule_before_after(tmp_path) -> None:
    root = _copy_fixture("fixture_a_hello", tmp_path)
    rule = _rule("target-metadata-26-1-2")
    changed, _notes = apply_rule_to_project(root, rule)
    assert set(changed) == {
        "src/main/resources/plugin.yml",
        "pom.xml",
    }
    plugin_expected = (root / "expected_after" / "target-metadata-26-1-2.plugin.yml").read_text(
        encoding="utf-8"
    )
    pom_expected = (root / "expected_after" / "target-metadata-26-1-2.pom.xml").read_text(
        encoding="utf-8"
    )
    assert (root / "src/main/resources/plugin.yml").read_text(encoding="utf-8") == plugin_expected
    assert (root / "pom.xml").read_text(encoding="utf-8") == pom_expected


@pytest.mark.parametrize("rule_id,fixture_name,java_rel,_expected_name", JAVA_RULES)
def test_applying_java_rule_twice_changes_nothing(
    rule_id, fixture_name, java_rel, _expected_name, tmp_path
) -> None:
    root = _copy_fixture(fixture_name, tmp_path)
    rule = _rule(rule_id)
    path = root / java_rel
    first, first_count = apply_rule_to_text(path.read_text(encoding="utf-8-sig"), rule)
    path.write_text(first, encoding="utf-8")
    second, second_count = apply_rule_to_text(path.read_text(encoding="utf-8"), rule)
    assert first_count >= 1
    assert second_count == 0
    assert second == first


def test_applying_metadata_rule_twice_changes_nothing(tmp_path) -> None:
    root = _copy_fixture("fixture_a_hello", tmp_path)
    rule = _rule("target-metadata-26-1-2")
    first_changed, _ = apply_rule_to_project(root, rule)
    second_changed, _ = apply_rule_to_project(root, rule)
    assert first_changed
    assert second_changed == []


def test_only_files_with_matches_are_modified(tmp_path) -> None:
    root = _copy_fixture("fixture_c_internals", tmp_path)
    before = _hash_tree(root)
    rule = _rule("server-internals-flag")
    apply_rule_to_project(root, rule)
    after = _hash_tree(root)
    changed = {name for name in before if before[name] != after.get(name)}
    assert changed == {"src/main/java/com/example/internals/InternalsPlugin.java"}


def test_invalid_rule_file_rejected_with_clear_message(tmp_path) -> None:
    bad_rule = tmp_path / "bad.yaml"
    bad_rule.write_text(
        "id: bad-rule\n"
        "platforms: [bukkit]\n"
        "from: '<=1.12.2'\n"
        "to: '>=1.13'\n"
        "match: thing\n"
        "action: rename\n"
        "result: other\n"
        "source: nowhere\n"
        "test: nowhere\n"
        "unexpected: true\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unknown fields"):
        load_rules(tmp_path)


def test_invalid_version_constraint_rejected_with_clear_message(tmp_path) -> None:
    bad_rule = tmp_path / "bad.yaml"
    bad_rule.write_text(
        "id: bad-rule\n"
        "platforms: [bukkit]\n"
        "from: 'sometime'\n"
        "to: '>=1.13'\n"
        "match: thing\n"
        "action: rename\n"
        "result: other\n"
        "source: nowhere\n"
        "test: nowhere\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="version constraint"):
        load_rules(tmp_path)


def test_rescan_has_fewer_findings_after_rules(tmp_path) -> None:
    root = _copy_fixture("fixture_b_materials", tmp_path)
    _init_git(root)
    result = apply_rules(
        root,
        source_version="1.12.2",
        target_version="26.1.2",
        platform="spigot",
    )
    assert len(result.findings_after) < len(result.findings_before)
    assert not any(
        item.category in {"legacy_material", "legacy_item_data"} for item in result.findings_after
    )


def test_rules_stage_creates_git_commit(tmp_path) -> None:
    root = _copy_fixture("fixture_a_hello", tmp_path)
    _init_git(root)
    result = apply_rules(
        root,
        source_version="1.12.2",
        target_version="26.1.2",
        platform="spigot",
    )
    assert result.commit
    log = subprocess.run(
        ["git", "log", "-1", "--pretty=%s"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    assert log.stdout.strip() == "rules: apply fixed rewrite rules"


def test_rule_applies_only_inside_requested_range() -> None:
    rule = _rule("target-metadata-26-1-2")
    assert rule_applies(rule, "1.12.2", "26.1.2", "spigot")
    assert not rule_applies(rule, "1.16.5", "1.21.4", "spigot")
    assert not rule_applies(rule, "1.12.2", "26.1.2", "forge")
