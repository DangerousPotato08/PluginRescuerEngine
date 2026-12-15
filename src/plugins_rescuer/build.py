"""Baseline build stage: build original project in Docker."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from plugins_rescuer.versioning import min_java_for


@dataclass
class BuildResult:
    success: bool
    exit_code: int | None
    jar_path: str | None
    log_path: str
    duration_seconds: float
    timed_out: bool
    image: str
    command: list[str]
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "exit_code": self.exit_code,
            "jar_path": self.jar_path,
            "log_path": self.log_path,
            "duration_seconds": round(self.duration_seconds, 3),
            "timed_out": self.timed_out,
            "image": self.image,
            "command": list(self.command),
            "error": self.error,
        }


def java_for_source(source_version: str) -> int:
    # Prefer version data; fall back to safe default (8) for old unknowns >=1.12.2.
    mj = min_java_for(source_version)
    return mj if mj is not None else 8


def maven_image_for_java(java_version: int) -> str:
    # Official Maven images with Temurin JDK.
    mapping = {
        8: "maven:3.9.9-eclipse-temurin-8",
        11: "maven:3.9.9-eclipse-temurin-11",
        16: "maven:3.8.7-eclipse-temurin-16",
        17: "maven:3.9.9-eclipse-temurin-17",
        21: "maven:3.9.9-eclipse-temurin-21",
        25: "maven:3.9.9-eclipse-temurin-25",
    }
    if java_version in mapping:
        return mapping[java_version]
    # pick nearest >= requested
    for v in sorted(mapping):
        if v >= java_version:
            return mapping[v]
    return mapping[25]


def docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        r = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return r.returncode == 0
    except Exception:  # noqa: BLE001
        return False


def build_maven_in_docker(
    project_dir: str | os.PathLike[str],
    *,
    java_version: int,
    timeout_seconds: int = 600,
    image: str | None = None,
    log_name: str = "baseline-build.log",
    extra_maven_args: list[str] | None = None,
    command_override: list[str] | None = None,
) -> BuildResult:
    """Build a Maven project inside Docker. Mounts only project_dir at /workspace."""
    project = Path(project_dir).resolve()
    if not project.is_dir():
        raise NotADirectoryError(f"Project directory does not exist: {project}")
    if shutil.which("docker") is None:
        raise RuntimeError("Docker is not available on PATH.")

    image = image or maven_image_for_java(java_version)
    logs_dir = project / ".plugins_rescuer_logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / log_name

    maven_args = command_override or ["mvn", "-B", "-ntp", "-DskipTests", "package"]
    if extra_maven_args and not command_override:
        maven_args.extend(extra_maven_args)

    container_name = f"plugins-rescuer-{os.getpid()}-{int(time.time() * 1000)}"
    cmd = [
        "docker",
        "run",
        "--name",
        container_name,
        "-v",
        f"{str(project)}:/workspace",
        "-w",
        "/workspace",
        image,
        *maven_args,
    ]

    start = time.monotonic()
    timed_out = False
    exit_code: int | None = None
    error: str | None = None
    proc: subprocess.Popen[str] | None = None
    with log_path.open("w", encoding="utf-8", errors="replace") as logf:
        logf.write(
            f"# image: {image}\n# container: {container_name}\n# command: {' '.join(cmd)}\n\n"
        )
        logf.flush()
        try:
            proc = subprocess.Popen(cmd, stdout=logf, stderr=subprocess.STDOUT, text=True)
            try:
                exit_code = proc.wait(timeout=timeout_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                error = f"Build timed out after {timeout_seconds} seconds."
                subprocess.run(
                    ["docker", "kill", container_name],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                try:
                    proc.wait(timeout=30)
                except Exception:  # noqa: BLE001
                    proc.kill()
                    proc.wait(timeout=10)
        except Exception as exc:  # noqa: BLE001
            error = f"Build failed to start: {exc}"
            if proc and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)
        finally:
            # ensure container is removed (no --rm so we can kill on timeout reliably)
            subprocess.run(
                ["docker", "rm", "-f", container_name],
                capture_output=True,
                text=True,
                check=False,
            )

    duration = time.monotonic() - start
    jar = _find_built_jar(project)
    success = exit_code == 0 and not timed_out and jar is not None
    if exit_code == 0 and not timed_out and jar is None:
        error = "Build command exited 0 but no jar was found in target/."
    return BuildResult(
        success=success,
        exit_code=exit_code,
        jar_path=str(jar) if jar else None,
        log_path=str(log_path),
        duration_seconds=duration,
        timed_out=timed_out,
        image=image,
        command=cmd,
        error=error,
    )


def _find_built_jar(project: Path) -> Path | None:
    target = project / "target"
    if not target.is_dir():
        return None
    jars = [
        p
        for p in target.glob("*.jar")
        if not p.name.startswith("original-")
        and not p.name.endswith("-sources.jar")
        and not p.name.endswith("-javadoc.jar")
    ]
    if not jars:
        return None
    return max(jars, key=lambda p: p.stat().st_mtime)
