"""Intake stage: copy project, detect build/platform/version, read plugin.yml."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import yaml
except Exception:  # noqa: BLE001
    yaml = None


SUPPORTED_PLATFORMS = ("bukkit", "spigot", "paper")


@dataclass
class IntakeResult:
    source_path: str
    work_path: str
    build_system: str | None
    plugin_yml: dict[str, Any] | None
    platform_detected: str | None
    source_version_detected: str | None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "work_path": self.work_path,
            "build_system": self.build_system,
            "plugin_yml": self.plugin_yml,
            "platform_detected": self.platform_detected,
            "source_version_detected": self.source_version_detected,
            "warnings": list(self.warnings),
        }


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def _parse_simple_yaml(text: str) -> dict[str, Any]:
    """Minimal YAML parser for plugin.yml (no dependency).

    Handles the subset used by plugin.yml: top-level scalars and one-level maps/lists.
    """
    # Try PyYAML if available
    if yaml is not None:
        data = yaml.safe_load(text)
        if not isinstance(data, dict):
            raise ValueError("plugin.yml must be a YAML mapping")
        return data

    data: dict[str, Any] = {}
    current_key: str | None = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" ") and ":" in line:
            key, value = line.split(":", 1)
            key = key.strip()
            value = value.strip()
            current_key = key
            if value == "":
                data[key] = {}
            else:
                data[key] = _coerce_scalar(value)
        elif line.startswith("    ") and current_key:
            # deeper nesting (commands.<name>.description) ignored
            continue
        elif line.startswith("  ") and current_key:
            stripped = line.strip()
            if stripped.startswith("- "):
                existing = data.get(current_key)
                if not isinstance(existing, list):
                    existing = []
                    data[current_key] = existing
                existing.append(_coerce_scalar(stripped[2:].strip()))
            elif ":" in stripped:
                k, v = stripped.split(":", 1)
                existing = data.get(current_key)
                if not isinstance(existing, dict):
                    existing = {}
                    data[current_key] = existing
                v = v.strip()
                existing[k.strip()] = {} if v == "" else _coerce_scalar(v)
    if not isinstance(data, dict):
        raise ValueError("plugin.yml must be a YAML mapping")
    return data


def _coerce_scalar(value: str) -> Any:
    if value.lower() in {"null", "~"}:
        return None
    if value.lower() == "true":
        return True
    if value.lower() == "false":
        return False
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    # numbers
    if re.fullmatch(r"[0-9]+(\.[0-9]+)?", value):
        if "." in value:
            return float(value)
        return int(value)
    return value


def detect_build_system(project_dir: Path) -> str | None:
    if (project_dir / "pom.xml").is_file():
        return "maven"
    for name in ("build.gradle", "build.gradle.kts"):
        if (project_dir / name).is_file():
            return "gradle"
    return None


def _find_plugin_yml(project_dir: Path) -> Path | None:
    candidates = [
        project_dir / "src" / "main" / "resources" / "plugin.yml",
        project_dir / "plugin.yml",
    ]
    for c in candidates:
        if c.is_file():
            return c
    # shallow search
    for p in project_dir.rglob("plugin.yml"):
        # avoid target/build dirs
        parts = {x.lower() for x in p.parts}
        if "target" in parts or "build" in parts:
            continue
        return p
    return None


def parse_plugin_yml(project_dir: Path) -> dict[str, Any]:
    path = _find_plugin_yml(project_dir)
    if path is None:
        raise ValueError("Missing plugin.yml. Expected src/main/resources/plugin.yml.")
    try:
        data = _parse_simple_yaml(_read_text(path))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Invalid plugin.yml at {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Invalid plugin.yml at {path}: must be a mapping")
    name = data.get("name")
    main = data.get("main")
    version = data.get("version")
    if not name or not isinstance(name, str):
        raise ValueError(f"Invalid plugin.yml at {path}: missing or invalid 'name'")
    if not main or not isinstance(main, str):
        raise ValueError(f"Invalid plugin.yml at {path}: missing or invalid 'main'")
    commands = data.get("commands")
    command_names: list[str] = []
    if isinstance(commands, dict):
        command_names = [str(k) for k in commands.keys()]
    elif commands is None:
        command_names = []
    else:
        raise ValueError(f"Invalid plugin.yml at {path}: 'commands' must be a mapping")
    api_version = data.get("api-version")
    if api_version is not None:
        api_version = str(api_version)
    return {
        "name": name,
        "version": str(version) if version is not None else None,
        "main": main,
        "api_version": api_version,
        "commands": command_names,
    }


def _detect_from_pom(project_dir: Path) -> tuple[str | None, str | None]:
    pom = project_dir / "pom.xml"
    if not pom.is_file():
        return None, None
    try:
        tree = ET.parse(pom)
    except Exception:  # noqa: BLE001
        return None, None
    root = tree.getroot()
    # strip namespace
    def tag(name: str) -> str:
        return name

    ns = ""
    if root.tag.startswith("{"):
        ns = root.tag.split("}", 1)[0] + "}"

    def findall_deps(elem: ET.Element) -> list[ET.Element]:
        deps = []
        for dep in elem.findall(f".//{ns}dependency"):
            deps.append(dep)
        return deps

    platform = None
    source_version = None
    for dep in findall_deps(root):
        gid = (dep.findtext(f"{ns}groupId") or "").strip()
        aid = (dep.findtext(f"{ns}artifactId") or "").strip()
        ver = (dep.findtext(f"{ns}version") or "").strip()
        gid_aid = (gid, aid)
        if gid_aid == ("org.spigotmc", "spigot-api"):
            platform = "spigot"
            source_version = _version_from_api_artifact(ver)
        elif gid_aid == ("org.bukkit", "bukkit"):
            platform = platform or "bukkit"
            source_version = source_version or _version_from_api_artifact(ver)
        elif gid_aid == ("io.papermc.paper", "paper-api"):
            platform = "paper"
            source_version = _version_from_api_artifact(ver)
        elif gid_aid in {
            ("com.destroystokyo.paper", "paper-api"),
            ("org.github.paperspigot", "paperspigot-api"),
        }:
            platform = platform or "paper"
            source_version = source_version or _version_from_api_artifact(ver)
    return platform, source_version


def _detect_from_gradle(project_dir: Path) -> tuple[str | None, str | None]:
    for name in ("build.gradle", "build.gradle.kts"):
        p = project_dir / name
        if not p.is_file():
            continue
        text = _read_text(p)
        platform = None
        version = None
        patterns = [
            (r"org\.spigotmc:spigot-api:([0-9][^\"']+)", "spigot"),
            (r"org\.bukkit:bukkit:([0-9][^\"']+)", "bukkit"),
            (r"io\.papermc\.paper:paper-api:([0-9][^\"']+)", "paper"),
            (r"com\.destroystokyo\.paper:paper-api:([0-9][^\"']+)", "paper"),
        ]
        for pat, plat in patterns:
            m = re.search(pat, text)
            if m:
                platform = plat
                version = _version_from_api_artifact(m.group(1))
                break
        if platform or version:
            return platform, version
    return None, None


def _version_from_api_artifact(version: str) -> str | None:
    # examples: 1.12.2-R0.1-SNAPSHOT, 26.1.2-R0.1-SNAPSHOT, 26.1.2.build.+
    m = re.match(r"^(\d+\.\d+(?:\.\d+)?)", version.strip())
    if not m:
        return None
    return m.group(1)


def detect_platform(
    project_dir: Path, plugin_yml: dict[str, Any] | None
) -> tuple[str | None, list[str]]:
    warnings: list[str] = []
    pom_platform, _ = _detect_from_pom(project_dir)
    gradle_platform, _ = _detect_from_gradle(project_dir)
    platform = pom_platform or gradle_platform
    # plugin.yml hint: api-version is not a reliable platform indicator.
    if platform is None:
        warnings.append("Could not detect platform from build files; defaulting to 'unknown'.")
    return platform, warnings


def detect_source_version(
    project_dir: Path, plugin_yml: dict[str, Any] | None
) -> tuple[str | None, list[str]]:
    warnings: list[str] = []
    _, pom_ver = _detect_from_pom(project_dir)
    _, gradle_ver = _detect_from_gradle(project_dir)
    version = pom_ver or gradle_ver
    if version:
        return version, warnings

    if plugin_yml:
        api_version = plugin_yml.get("api_version")
        if api_version:
            # api-version is usually "1.20" or "1.13" not full patch; keep as-is but warn
            ver = str(api_version).strip().strip("'\"")
            if ver:
                warnings.append(
                    "Source version inferred from plugin.yml api-version "
                    f"'{ver}' (may be incomplete)."
                )
                return ver, warnings

    warnings.append("Could not detect source Minecraft version; marked as unknown.")
    return None, warnings


def copy_project_to_workdir(source: Path, work_dir: Path) -> None:
    if work_dir.exists():
        raise FileExistsError(
            f"Work directory already exists: {work_dir}. Refusing to overwrite."
        )
    shutil.copytree(source, work_dir)


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def init_git_repo(work_dir: Path) -> list[str]:
    warnings: list[str] = []
    if not shutil.which("git"):
        warnings.append("git not found on PATH; skipped git init for work copy.")
        return warnings
    r = _git("init", cwd=work_dir)
    if r.returncode != 0:
        warnings.append(f"git init failed: {(r.stderr or r.stdout).strip()}")
        return warnings
    _git("add", "-A", cwd=work_dir)
    c = _git("commit", "-m", "intake: copy original project", cwd=work_dir)
    if c.returncode != 0:
        msg = (c.stderr or c.stdout).strip()
        # git may fail without user.name/email; record but do not fail intake
        warnings.append(f"git commit failed (non-fatal): {msg}")
    return warnings


def hash_tree(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        result[rel] = h.hexdigest()
    return result


def default_work_dir(source: Path) -> Path:
    return source.parent / f"{source.name}_rescued"


def run_intake(
    source_project: str | os.PathLike[str],
    *,
    platform_flag: str,
    source_version_flag: str,
    work_dir: str | os.PathLike[str] | None = None,
) -> IntakeResult:
    source = Path(source_project).resolve()
    if not source.exists():
        raise FileNotFoundError(f"Project path does not exist: {source}")
    if not source.is_dir():
        raise NotADirectoryError(f"Project path is not a directory: {source}")

    work = Path(work_dir).resolve() if work_dir else default_work_dir(source)
    copy_project_to_workdir(source, work)

    warnings: list[str] = []
    build_system = detect_build_system(work)
    if build_system is None:
        warnings.append("No supported build system detected (expected pom.xml or build.gradle).")

    plugin_yml = parse_plugin_yml(work)  # raises clear error if missing/invalid

    detected_platform, pw = detect_platform(work, plugin_yml)
    warnings.extend(pw)
    detected_version, vw = detect_source_version(work, plugin_yml)
    warnings.extend(vw)

    if detected_platform and detected_platform != platform_flag:
        warnings.append(
            f"Platform flag '{platform_flag}' differs from detected platform "
            f"'{detected_platform}'. Using flag value."
        )
    if detected_version and detected_version != source_version_flag:
        warnings.append(
            f"Source version flag '{source_version_flag}' differs from detected version "
            f"'{detected_version}'. Using flag value."
        )
    if not detected_platform:
        # keep as unknown but not an error
        pass

    warnings.extend(init_git_repo(work))

    return IntakeResult(
        source_path=str(source),
        work_path=str(work),
        build_system=build_system,
        plugin_yml=plugin_yml,
        platform_detected=detected_platform,
        source_version_detected=detected_version,
        warnings=warnings,
    )
