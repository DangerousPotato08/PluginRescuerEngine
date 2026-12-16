"""Baseline build stage: build original project in Docker."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from plugins_rescuer.versioning import min_java_for

MAVEN_CACHE_VOLUME = "plugins-rescuer-maven-cache"
_PAPER_GROUP_ID = "io.papermc.paper"
_PAPER_ARTIFACT_ID = "paper-api"
_ERROR_LINE_RE = re.compile(
    r"^\[ERROR\]\s+(?P<file>.+?):\[(?P<line>\d+),(?P<column>\d+)\]\s*(?P<message>.*)$"
)


@dataclass(frozen=True)
class CompileError:
    file: str
    line: int
    column: int
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "message": self.message,
        }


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
    errors: tuple[CompileError, ...] = ()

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
            "errors": [item.to_dict() for item in self.errors],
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
        25: "maven:3.10.2-eclipse-temurin-25",
    }

    if java_version in mapping:
        return mapping[java_version]
    # pick nearest >= requested
    for v in sorted(mapping):
        if v >= java_version:
            return mapping[v]
    return mapping[25]


def ensure_maven_cache() -> str:
    if shutil.which("docker") is None:
        raise RuntimeError("Docker is not available on PATH.")
    try:
        inspect = subprocess.run(
            ["docker", "volume", "inspect", MAVEN_CACHE_VOLUME],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if inspect.returncode != 0:
            created = subprocess.run(
                ["docker", "volume", "create", MAVEN_CACHE_VOLUME],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if created.returncode != 0:
                details = (created.stderr or created.stdout).strip()
                raise RuntimeError(f"Could not create Maven cache volume: {details}")
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Timed out while preparing the Maven cache volume.") from exc
    return MAVEN_CACHE_VOLUME


def paper_api_dependency_from_pom(project_dir: str | os.PathLike[str]) -> dict[str, str]:
    pom = Path(project_dir).resolve() / "pom.xml"
    if not pom.is_file():
        raise ValueError("pom.xml is missing; Paper API resolution supports Maven only.")
    try:
        tree = ET.parse(pom)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid pom.xml: {exc}") from exc
    root = tree.getroot()
    namespace = ""
    if root.tag.startswith("{"):
        namespace = root.tag.split("}", 1)[0] + "}"
    for dependency in root.findall(f".//{namespace}dependency"):
        group_id = (dependency.findtext(f"{namespace}groupId") or "").strip()
        artifact_id = (dependency.findtext(f"{namespace}artifactId") or "").strip()
        version = (dependency.findtext(f"{namespace}version") or "").strip()
        if (group_id, artifact_id) == (_PAPER_GROUP_ID, _PAPER_ARTIFACT_ID):
            if not version:
                raise ValueError("paper-api dependency in pom.xml has no version.")
            return {
                "group_id": group_id,
                "artifact_id": artifact_id,
                "version": version,
            }
    raise ValueError(
        f"pom.xml must declare {_PAPER_GROUP_ID}:{_PAPER_ARTIFACT_ID} before target build."
    )


def parse_maven_errors(log_text: str) -> tuple[CompileError, ...]:
    errors: list[CompileError] = []
    seen: set[tuple[str, int, int, str]] = set()
    for raw_line in log_text.splitlines():
        match = _ERROR_LINE_RE.match(raw_line)
        if not match:
            continue
        file_name = match.group("file").strip()
        if file_name.startswith("/workspace/"):
            file_name = file_name[len("/workspace/") :]
        item = CompileError(
            file=file_name,
            line=int(match.group("line")),
            column=int(match.group("column")),
            message=match.group("message").strip(),
        )
        key = (item.file, item.line, item.column, item.message)
        if key in seen:
            continue
        seen.add(key)
        errors.append(item)
    return tuple(errors)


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
    """Build a Maven project inside Docker with the shared Maven cache volume."""
    project = Path(project_dir).resolve()
    if not project.is_dir():
        raise NotADirectoryError(f"Project directory does not exist: {project}")
    if shutil.which("docker") is None:
        raise RuntimeError("Docker is not available on PATH.")

    image = image or maven_image_for_java(java_version)
    cache_volume = ensure_maven_cache()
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
        "-v",
        f"{cache_volume}:/root/.m2/repository",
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


def build_target_with_paper(
    project_dir: str | os.PathLike[str],
    *,
    target_version: str,
    timeout_seconds: int = 600,
) -> BuildResult:
    dependency = paper_api_dependency_from_pom(project_dir)
    if target_version not in dependency["version"]:
        raise ValueError(
            f"Paper API version {dependency['version']!r} in pom.xml does not match "
            f"target version {target_version!r}."
        )
    result = build_maven_in_docker(
        project_dir,
        java_version=java_for_source(target_version),
        timeout_seconds=timeout_seconds,
        log_name="target-build.log",
    )
    log_path = Path(result.log_path)
    errors = parse_maven_errors(log_path.read_text(encoding="utf-8", errors="replace"))
    return replace(result, errors=errors)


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
