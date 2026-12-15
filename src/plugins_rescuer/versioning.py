from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Any

_VERSION_RE = re.compile(r"^(?P<major>\d+)\.(?P<minor>\d+)(?:\.(?P<patch>\d+))?$")

# Minecraft's 2026 scheme uses two segments as year.drop (e.g. 26.1) with optional patch (26.1.2).
# Legacy scheme uses 1.minor.patch (e.g. 1.12.2). We normalize both to (major, minor, patch).


@dataclass(frozen=True, order=True)
class MinecraftVersion:
    major: int
    minor: int
    patch: int

    @classmethod
    def parse(cls, value: str) -> MinecraftVersion:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Version must be a non-empty string like '1.12.2' or '26.1.2'.")
        match = _VERSION_RE.fullmatch(value.strip())
        if not match:
            raise ValueError(
                f"Invalid Minecraft version {value!r}. Expected forms like '1.12.2' or '26.1.2'."
            )
        major = int(match.group("major"))
        minor = int(match.group("minor"))
        patch = int(match.group("patch") or 0)
        return cls(major=major, minor=minor, patch=patch)

    def __str__(self) -> str:
        if self.major >= 26 and self.patch == 0:
            # Keep 26.1 as two segments unless patch exists; also accept 26.1.0 never emitted.
            # But preserve canonical string: 26.1 -> "26.1", 26.1.2 -> "26.1.2"
            return f"{self.major}.{self.minor}"
        if self.major >= 26:
            return f"{self.major}.{self.minor}.{self.patch}"
        # legacy 1.x.y always shows three segments
        return f"{self.major}.{self.minor}.{self.patch}"

    @property
    def key(self) -> tuple[int, int, int]:
        return (self.major, self.minor, self.patch)


def parse_version(value: str) -> MinecraftVersion:
    return MinecraftVersion.parse(value)


def compare_versions(a: str, b: str) -> int:
    va = parse_version(a)
    vb = parse_version(b)
    return (va.key > vb.key) - (va.key < vb.key)


@lru_cache(maxsize=1)
def load_version_data() -> dict[str, Any]:
    data_path = resources.files("plugins_rescuer.data").joinpath("minecraft_versions.json")
    with data_path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=1)
def _version_index() -> dict[str, dict[str, Any]]:
    data = load_version_data()
    return {entry["version"]: entry for entry in data["versions"]}


def get_version_entry(version: str) -> dict[str, Any] | None:
    # normalize through parser so 26.1.0 not accepted; lookup by canonical forms
    parsed = parse_version(version)
    # try exact string first
    idx = _version_index()
    if version in idx:
        return idx[version]
    # try normalized string
    norm = str(parsed)
    if norm in idx:
        return idx[norm]
    # try alternate 1.x form (1.20 -> 1.20.0 not in our data) / 26.x
    alt = f"{parsed.major}.{parsed.minor}.{parsed.patch}"
    return idx.get(alt)


def known_versions() -> list[str]:
    return [entry["version"] for entry in load_version_data()["versions"]]


def is_known_version(version: str) -> bool:
    return get_version_entry(version) is not None


def has_paper_api(version: str) -> bool:
    entry = get_version_entry(version)
    return bool(entry and entry.get("paper_api"))


def min_java_for(version: str) -> int | None:
    entry = get_version_entry(version)
    if not entry:
        return None
    return entry.get("min_java")


MIN_SUPPORTED_SOURCE = MinecraftVersion.parse("1.12.2")


def validate_source_version(version: str) -> MinecraftVersion:
    parsed = parse_version(version)
    if parsed < MIN_SUPPORTED_SOURCE:
        raise ValueError(
            f"Source version {version!r} is below minimum supported 1.12.2. "
            "Plugins older than 1.12.2 are not supported."
        )
    return parsed


def validate_version_pair(source: str, target: str) -> tuple[MinecraftVersion, MinecraftVersion]:
    src = validate_source_version(source)
    tgt = parse_version(target)
    if not (tgt > src):
        raise ValueError(
            f"Target version {target!r} must be newer than source version {source!r}."
        )
    if not has_paper_api(target):
        known = get_version_entry(target)
        if known is None:
            raise ValueError(
                f"Target version {target!r} is not a known Minecraft release in the version data. "
                "Use a known Minecraft Java release (see data/minecraft_versions.json)."
            )
        raise ValueError(
            f"Target version {target!r} has no Paper API build available. "
            "Choose a target version where Paper API exists."
        )
    return src, tgt
