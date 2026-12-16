"""Unit tests for build stage (no Docker required)."""

import shutil
from pathlib import Path

import pytest

from plugins_rescuer.build import (
    _find_built_jar,
    build_target_with_paper,
    java_for_source,
    maven_image_for_java,
    paper_api_dependency_from_pom,
    parse_maven_errors,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_java_for_source_from_data():
    assert java_for_source("1.12.2") == 8
    assert java_for_source("1.18") == 17
    assert java_for_source("1.20.5") == 21
    assert java_for_source("26.1.2") == 25


def test_java_for_unknown_defaults_to_8():
    # unknown but should not crash
    assert java_for_source("1.99.9") == 8


def test_maven_image_for_java():
    assert maven_image_for_java(8) == "maven:3.9.9-eclipse-temurin-8"
    assert maven_image_for_java(17) == "maven:3.9.9-eclipse-temurin-17"
    assert maven_image_for_java(21) == "maven:3.9.9-eclipse-temurin-21"
    assert maven_image_for_java(25) == "maven:3.10.2-eclipse-temurin-25"


def test_find_built_jar_ignores_original(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    (target / "original-foo-1.0.jar").write_bytes(b"x")
    (target / "foo-1.0-sources.jar").write_bytes(b"x")
    real = target / "foo-1.0.jar"
    real.write_bytes(b"x")
    assert _find_built_jar(tmp_path) == real


def test_paper_api_dependency_from_pom(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    source = FIXTURES / "fixture_a_hello" / "expected_after" / "target-metadata-26-1-2.pom.xml"
    shutil.copy(source, project / "pom.xml")
    assert paper_api_dependency_from_pom(project) == {
        "group_id": "io.papermc.paper",
        "artifact_id": "paper-api",
        "version": "[26.1.2.build,)",
    }


def test_paper_api_dependency_from_pom_missing_dependency(tmp_path):
    (tmp_path / "pom.xml").write_text("<project></project>", encoding="utf-8")
    with pytest.raises(ValueError, match="paper-api"):
        paper_api_dependency_from_pom(tmp_path)


def test_build_target_with_paper_rejects_version_mismatch(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    source = FIXTURES / "fixture_a_hello" / "expected_after" / "target-metadata-26-1-2.pom.xml"
    shutil.copy(source, project / "pom.xml")
    with pytest.raises(ValueError, match="does not match"):
        build_target_with_paper(project, target_version="1.21.4")


def test_parse_maven_errors_extracts_structured_entries():
    log = "\n".join(
        [
            "[INFO] Building plugin",
            "[ERROR] COMPILATION ERROR :",
            (
                "[ERROR] /workspace/src/main/java/com/example/Bad.java:[3,26] "
                "package net.minecraft.server does not exist"
            ),
            "[ERROR] /workspace/src/main/java/com/example/Bad.java:[4,9] cannot find symbol",
            "[ERROR] /workspace/src/main/java/com/example/Bad.java:[4,9] cannot find symbol",
        ]
    )
    errors = parse_maven_errors(log)
    assert [(item.file, item.line, item.column) for item in errors] == [
        ("src/main/java/com/example/Bad.java", 3, 26),
        ("src/main/java/com/example/Bad.java", 4, 9),
    ]
    assert errors[0].message == "package net.minecraft.server does not exist"
