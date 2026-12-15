from __future__ import annotations

from dataclasses import dataclass

SUPPORTED_PLATFORMS = ("bukkit", "spigot", "paper")


@dataclass(frozen=True)
class JobOptions:
    platform: str
    source_version: str
    target_version: str
    project_path: str


def run_job(options: JobOptions) -> dict:
    """Run the upgrade pipeline and return a report dict.

    Stage 0 skeleton: validates inputs and returns a minimal report.
    Later stages add intake, scan, rules, build, AI loop, server test.
    """
    from plugins_rescuer.versioning import validate_version_pair

    validate_version_pair(options.source_version, options.target_version)
    if options.platform not in SUPPORTED_PLATFORMS:
        raise ValueError(
            f"Unsupported platform {options.platform!r}. "
            f"Supported: {', '.join(SUPPORTED_PLATFORMS)}"
        )
    return {
        "status": "not_implemented",
        "platform": options.platform,
        "from": options.source_version,
        "to": options.target_version,
        "project_path": options.project_path,
        "levels_reached": [],
        "findings": [],
        "notes": ["Pipeline stages not implemented yet (Stage 0 skeleton)."],
    }
