from __future__ import annotations

from dataclasses import dataclass

SUPPORTED_PLATFORMS = ("bukkit", "spigot", "paper")


@dataclass(frozen=True)
class JobOptions:
    platform: str
    source_version: str
    target_version: str
    project_path: str
    work_dir: str | None = None


def run_job(options: JobOptions) -> dict:
    """Run the upgrade pipeline and return a report dict.

    Stage 1: validates inputs and performs intake (copy + detect). Later stages add
    scan, rules, build, AI loop, server test.
    """
    from plugins_rescuer.intake import run_intake
    from plugins_rescuer.versioning import validate_version_pair

    validate_version_pair(options.source_version, options.target_version)
    if options.platform not in SUPPORTED_PLATFORMS:
        raise ValueError(
            f"Unsupported platform {options.platform!r}. "
            f"Supported: {', '.join(SUPPORTED_PLATFORMS)}"
        )

    intake = run_intake(
        options.project_path,
        platform_flag=options.platform,
        source_version_flag=options.source_version,
        work_dir=options.work_dir,
    )
    return {
        "status": "intake_complete",
        "platform": options.platform,
        "from": options.source_version,
        "to": options.target_version,
        "project_path": intake.source_path,
        "work_path": intake.work_path,
        "build_system": intake.build_system,
        "plugin_yml": intake.plugin_yml,
        "platform_detected": intake.platform_detected,
        "source_version_detected": intake.source_version_detected,
        "warnings": intake.warnings,
        "levels_reached": [],
        "findings": [],
        "notes": ["Intake complete. Later pipeline stages not implemented yet."],
    }