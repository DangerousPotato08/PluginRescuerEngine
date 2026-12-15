"""Unit tests for build stage (no Docker required)."""

from plugins_rescuer.build import _find_built_jar, java_for_source, maven_image_for_java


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
    assert maven_image_for_java(25) == "maven:3.9.9-eclipse-temurin-25"


def test_find_built_jar_ignores_original(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    (target / "original-foo-1.0.jar").write_bytes(b"x")
    (target / "foo-1.0-sources.jar").write_bytes(b"x")
    real = target / "foo-1.0.jar"
    real.write_bytes(b"x")
    assert _find_built_jar(tmp_path) == real
