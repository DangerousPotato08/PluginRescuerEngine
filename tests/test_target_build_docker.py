"""Docker integration tests for Stage 5 target builds."""

import shutil
import subprocess
from pathlib import Path

import pytest

from plugins_rescuer.build import build_target_with_paper, docker_available
from plugins_rescuer.rules import apply_rules

FIXTURES = Path(__file__).resolve().parent / "fixtures"

pytestmark = pytest.mark.skipif(not docker_available(), reason="Docker daemon not available")


def _copy_fixture(name: str, tmp_path: Path) -> Path:
    destination = tmp_path / name
    shutil.copytree(FIXTURES / name, destination)
    return destination


def _init_git(root: Path) -> None:
    subprocess.run(["git", "init"], cwd=root, capture_output=True, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, capture_output=True, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Stage 5 Test",
            "-c",
            "user.email=stage5@example.invalid",
            "commit",
            "-m",
            "initial",
        ],
        cwd=root,
        capture_output=True,
        check=True,
    )


def _apply_rules(root: Path) -> None:
    apply_rules(
        root,
        source_version="1.12.2",
        target_version="26.1.2",
        platform="spigot",
    )


def test_fixture_a_compiles_against_target(tmp_path) -> None:
    root = _copy_fixture("fixture_a_hello", tmp_path)
    _init_git(root)
    _apply_rules(root)
    result = build_target_with_paper(root, target_version="26.1.2", timeout_seconds=600)
    assert result.success is True
    assert result.jar_path is not None
    assert Path(result.jar_path).is_file()
    assert result.errors == ()


def test_broken_fixture_produces_structured_errors(tmp_path) -> None:
    root = _copy_fixture("fixture_a_hello", tmp_path)
    _init_git(root)
    _apply_rules(root)
    java = root / "src" / "main" / "java" / "com" / "example" / "hello" / "HelloPlugin.java"
    java.write_text(
        "package com.example.hello; public class Broken { public void x( { }",
        encoding="utf-8",
    )
    result = build_target_with_paper(root, target_version="26.1.2", timeout_seconds=600)
    assert result.success is False
    assert result.errors
    assert any(
        item.file.endswith("HelloPlugin.java") and item.line == 1 for item in result.errors
    )


def test_fixture_c_fails_with_internals_import_error(tmp_path) -> None:
    root = _copy_fixture("fixture_c_internals", tmp_path)
    _init_git(root)
    _apply_rules(root)
    result = build_target_with_paper(root, target_version="26.1.2", timeout_seconds=600)
    assert result.success is False
    assert any(
        item.file.endswith("InternalsPlugin.java")
        and ("net.minecraft.server" in item.message or "MinecraftServer" in item.message)
        for item in result.errors
    )
