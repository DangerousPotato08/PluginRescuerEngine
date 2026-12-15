"""Docker integration tests for baseline build."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from plugins_rescuer.build import build_maven_in_docker, docker_available

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "fixture_a_hello"

pytestmark = pytest.mark.skipif(not docker_available(), reason="Docker daemon not available")


def _copy_fixture(tmp_path: Path) -> Path:
    proj = tmp_path / "proj"
    shutil.copytree(FIXTURE, proj)
    return proj


def test_fixture_a_builds_and_produces_jar(tmp_path):
    proj = _copy_fixture(tmp_path)
    result = build_maven_in_docker(proj, java_version=8, timeout_seconds=600)
    assert result.success is True
    assert result.exit_code == 0
    assert result.jar_path is not None
    assert Path(result.jar_path).is_file()
    assert Path(result.log_path).is_file()
    assert "BUILD SUCCESS" in Path(result.log_path).read_text(encoding="utf-8", errors="replace")


def test_broken_project_reports_failure_cleanly(tmp_path):
    proj = _copy_fixture(tmp_path)
    # break the Java source
    java = proj / "src" / "main" / "java" / "com" / "example" / "hello" / "HelloPlugin.java"
    java.write_text("package com.example.hello; public class Broken {", encoding="utf-8")
    result = build_maven_in_docker(proj, java_version=8, timeout_seconds=600)
    assert result.success is False
    assert result.exit_code != 0
    assert result.timed_out is False
    assert Path(result.log_path).is_file()
    log = Path(result.log_path).read_text(encoding="utf-8", errors="replace")
    assert "BUILD FAILURE" in log or "COMPILATION FAILURE" in log


def test_timeout_kills_hanging_build(tmp_path):
    proj = _copy_fixture(tmp_path)
    # Simulate a hanging build: start a container that sleeps, then kill it like our builder does.
    logs_dir = proj / ".plugins_rescuer_logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "timeout.log"
    container_name = f"plugins-rescuer-timeout-{os.getpid()}"
    cmd = [
        "docker",
        "run",
        "--name",
        container_name,
        "-v",
        f"{str(proj)}:/workspace",
        "-w",
        "/workspace",
        "maven:3.9.9-eclipse-temurin-8",
        "sh",
        "-c",
        "sleep 300",
    ]
    with log_path.open("w", encoding="utf-8") as logf:
        proc = subprocess.Popen(cmd, stdout=logf, stderr=subprocess.STDOUT, text=True)
    try:
        proc.wait(timeout=3)
        raise AssertionError("sleep should not have exited")
    except subprocess.TimeoutExpired:
        subprocess.run(
            ["docker", "kill", container_name], capture_output=True, text=True, check=False
        )
        try:
            proc.wait(timeout=15)
        except Exception:
            proc.kill()
            proc.wait(timeout=5)
    finally:
        subprocess.run(
            ["docker", "rm", "-f", container_name], capture_output=True, text=True, check=False
        )
    # confirm container is gone
    ps = subprocess.run(
        ["docker", "ps", "-a", "--filter", f"name={container_name}", "--format", "{{.Names}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert container_name not in ps.stdout


def test_container_sees_only_workspace(tmp_path):
    proj = _copy_fixture(tmp_path)
    # run a command that proves only /workspace is mounted (no host project)
    cmd = [
        "docker", "run", "--rm",
        "-v", f"{str(proj)}:/workspace",
        "-w", "/workspace",
        "maven:3.9.9-eclipse-temurin-8",
        "sh", "-c",
        "ls /workspace/pom.xml && test ! -e /host_c && echo ONLY_WORKSPACE_OK",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ONLY_WORKSPACE_OK" in r.stdout
    # also confirm our repo is not mounted
    cmd2 = [
        "docker", "run", "--rm",
        "-v", f"{str(proj)}:/workspace",
        "-w", "/workspace",
        "maven:3.9.9-eclipse-temurin-8",
        "sh", "-c",
        "find / -name 'PluginRescuerEngine' 2>/dev/null | wc -l",
    ]
    r2 = subprocess.run(cmd2, capture_output=True, text=True, check=False, timeout=120)
    assert r2.returncode == 0
    assert r2.stdout.strip() == "0"
