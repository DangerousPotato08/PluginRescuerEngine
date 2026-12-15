"""Intake tests against fixture plugins."""

import json
from pathlib import Path

import pytest

from plugins_rescuer.intake import detect_build_system, hash_tree, run_intake

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURE_NAMES = ["fixture_a_hello", "fixture_b_materials", "fixture_c_internals"]


def _load_expected(name: str) -> dict:
    return json.loads((FIXTURES / name / "expected_intake.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("fixture", FIXTURE_NAMES)
def test_detection_matches_golden(fixture, tmp_path):
    source = FIXTURES / fixture
    expected = _load_expected(fixture)
    work_dir = tmp_path / "work"
    result = run_intake(
        source,
        platform_flag="spigot",
        source_version_flag="1.12.2",
        work_dir=work_dir,
    )
    assert result.build_system == expected["build_system"]
    assert result.platform_detected == expected["platform_detected"]
    assert result.source_version_detected == expected["source_version_detected"]
    assert result.plugin_yml == expected["plugin_yml"]
    # golden warnings are the baseline; runtime may add git-related non-fatal warnings
    for w in expected["warnings"]:
        assert w in result.warnings


@pytest.mark.parametrize("fixture", FIXTURE_NAMES)
def test_original_unchanged_after_intake(fixture, tmp_path):
    source = FIXTURES / fixture
    before = hash_tree(source)
    work_dir = tmp_path / "work"
    run_intake(source, platform_flag="spigot", source_version_flag="1.12.2", work_dir=work_dir)
    after = hash_tree(source)
    assert before == after


def test_mismatch_produces_warning(tmp_path):
    source = FIXTURES / "fixture_a_hello"
    result = run_intake(
        source,
        platform_flag="bukkit",
        source_version_flag="1.16.5",
        work_dir=tmp_path / "work",
    )
    joined = "\n".join(result.warnings)
    assert "differs from detected platform" in joined
    assert "differs from detected version" in joined
    # flags remain authoritative in the pipeline report; intake records the mismatch
    assert result.platform_detected == "spigot"
    assert result.source_version_detected == "1.12.2"


def test_missing_plugin_yml_gives_clear_error(tmp_path):
    proj = tmp_path / "bad"
    proj.mkdir()
    (proj / "pom.xml").write_text("<project></project>", encoding="utf-8")
    with pytest.raises(ValueError) as exc:
        run_intake(
            proj,
            platform_flag="spigot",
            source_version_flag="1.12.2",
            work_dir=tmp_path / "w",
        )
    assert "plugin.yml" in str(exc.value).lower()


def test_invalid_plugin_yml_gives_clear_error(tmp_path):
    proj = tmp_path / "bad"
    (proj / "src" / "main" / "resources").mkdir(parents=True)
    (proj / "pom.xml").write_text("<project></project>", encoding="utf-8")
    # missing required name/main
    (proj / "src" / "main" / "resources" / "plugin.yml").write_text(
        "version: 1.0\n", encoding="utf-8"
    )
    with pytest.raises(ValueError) as exc:
        run_intake(
            proj,
            platform_flag="spigot",
            source_version_flag="1.12.2",
            work_dir=tmp_path / "w",
        )
    msg = str(exc.value).lower()
    assert "plugin.yml" in msg
    assert "name" in msg or "main" in msg


def test_detect_build_system_gradle(tmp_path):
    (tmp_path / "build.gradle").write_text("plugins {}", encoding="utf-8")
    assert detect_build_system(tmp_path) == "gradle"


def test_work_dir_is_copy_not_same_path(tmp_path):
    source = FIXTURES / "fixture_a_hello"
    work = tmp_path / "work"
    result = run_intake(source, platform_flag="spigot", source_version_flag="1.12.2", work_dir=work)
    assert Path(result.work_path) == work.resolve()
    assert Path(result.source_path) == source.resolve()
    assert Path(result.work_path) != Path(result.source_path)
    assert (work / "pom.xml").is_file()
