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
    run_baseline: bool = False


def run_job(options: JobOptions) -> dict:
    """Run the upgrade pipeline and return a report dict.

    Stage 2: validates inputs, performs intake, runs baseline build in Docker.
    Later stages add scan, rules, target build, AI loop, server test.
    """
    from plugins_rescuer.build import build_maven_in_docker, docker_available, java_for_source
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

    baseline = None
    status = "intake_complete"
    notes = ["Intake complete."]
    if options.run_baseline and intake.build_system == "maven":
        if not docker_available():
            notes.append("Docker daemon not available; baseline build skipped.")
            status = "intake_complete"
        else:
            baseline = build_maven_in_docker(
                intake.work_path,
                java_version=java_for_source(options.source_version),
                log_name="baseline-build.log",
            ).to_dict()
            status = "baseline_complete" if baseline["success"] else "baseline_failed"
            notes.append("Baseline build ran in Docker.")
    elif options.run_baseline:
        notes.append(
            f"Baseline build not supported for build system {intake.build_system!r} (Maven only)."
        )
    else:
        notes.append("Baseline build skipped (run_baseline=False).")

    notes.append("Later pipeline stages not implemented yet.")
    return {
        "status": status,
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
        "baseline": baseline,
        "levels_reached": [],
        "findings": [],
        "notes": notes,
    }