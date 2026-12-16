from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SUPPORTED_PLATFORMS = ("bukkit", "spigot", "paper")


@dataclass(frozen=True)
class JobOptions:
    platform: str
    source_version: str
    target_version: str
    project_path: str
    work_dir: str | None = None
    run_baseline: bool = False
    run_rules: bool = True
    run_target_build: bool = True
    run_api_diff: bool = True
    run_ai_loop: bool = False
    ai_client: Any = None
    ai_max_attempts_per_file: int = 3
    ai_max_total_cost_usd: float = 1.0


def run_job(options: JobOptions) -> dict:
    """Run the upgrade pipeline and return a report dict.

    Stage 7: validates inputs, intake, baseline, scan, rules, API differences,
    target build and optional mockable AI loop.
    Later stages add server test and report.
    """
    from plugins_rescuer.ai_loop import run_ai_fix_loop
    from plugins_rescuer.api_diff import analyze_api_differences
    from plugins_rescuer.build import (
        build_maven_in_docker,
        build_target_with_paper,
        docker_available,
        java_for_source,
    )
    from plugins_rescuer.intake import run_intake
    from plugins_rescuer.rules import apply_rules
    from plugins_rescuer.scan import scan_project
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

    findings_before = scan_project(intake.work_path)
    rules_result = None
    if options.run_rules and status != "baseline_failed":
        rules_result = apply_rules(
            intake.work_path,
            source_version=options.source_version,
            target_version=options.target_version,
            platform=options.platform,
        )
        status = "rules_complete"
        notes.append(f"Applied {len(rules_result.applied_rules)} fixed rule(s) and committed them.")
        notes.extend(rules_result.notes)
    elif options.run_rules:
        notes.append("Rules skipped because the baseline build failed.")
    else:
        notes.append("Rules skipped (run_rules=False).")

    findings_after = rules_result.findings_after if rules_result else findings_before
    api_diff = None
    reported_before: list[dict] = [item.to_dict() for item in findings_before]
    reported_after: list[dict] = [item.to_dict() for item in findings_after]
    if options.run_api_diff and status != "baseline_failed":
        api_diff = analyze_api_differences(
            findings_before,
            findings_after,
            options.source_version,
            options.target_version,
        )
        reported_before = list(api_diff.findings_before)
        reported_after = list(api_diff.findings_after)
        notes.extend(api_diff.notes)
        status = "api_diff_complete"
    elif options.run_api_diff:
        notes.append("API differences skipped because the baseline build failed.")
    else:
        notes.append("API differences skipped (run_api_diff=False).")

    target_build = None
    ai_loop = None
    if options.run_target_build and status != "baseline_failed":
        if intake.build_system != "maven":
            notes.append(
                f"Target build not supported for build system {intake.build_system!r} (Maven only)."
            )
        elif not docker_available():
            notes.append("Docker daemon not available; target build skipped.")
        else:
            try:
                result = build_target_with_paper(
                    intake.work_path,
                    target_version=options.target_version,
                )
                target_build = result.to_dict()
                status = "target_build_complete" if result.success else "target_build_failed"
                notes.append(f"Target build {'passed' if result.success else 'failed'} in Docker.")
                if not result.success:
                    notes.append(f"Structured compiler errors: {len(result.errors)}.")
                    if options.run_ai_loop and options.ai_client is not None:
                        notes.append("Starting AI fix loop for target build errors.")
                        ai_loop = run_ai_fix_loop(
                            intake.work_path,
                            errors=list(result.errors),
                            findings=reported_after,
                            ai_client=options.ai_client,
                            build_fn=lambda: build_target_with_paper(
                                intake.work_path, target_version=options.target_version
                            ),
                            max_attempts_per_file=options.ai_max_attempts_per_file,
                            max_total_cost_usd=options.ai_max_total_cost_usd,
                        ).to_dict()
                        if ai_loop.get("final_build"):
                            target_build = ai_loop["final_build"]
                        status = (
                            "target_build_complete"
                            if target_build.get("success")
                            else "target_build_failed"
                        )
                        notes.append(
                            f"AI loop stopped: {ai_loop.get('stopped_reason')} "
                            f"(applied={ai_loop.get('applied')}, "
                            f"cost_usd={ai_loop.get('total_cost_usd')})."
                        )
                        if not target_build.get("success"):
                            notes.append(
                                "Stopping before later stages because the target build failed."
                            )
                    elif options.run_ai_loop:
                        notes.append("AI loop requested but no ai_client was provided; skipped.")
                        notes.append(
                            "Stopping before later stages because the target build failed."
                        )
                    else:
                        notes.append(
                            "Stopping before later stages because the target build failed."
                        )
            except ValueError as exc:
                target_build = {"success": False, "error": str(exc), "errors": []}
                status = "target_build_failed"
                notes.append(f"Target build could not start: {exc}")
    elif options.run_target_build:
        notes.append("Target build skipped because the baseline build failed.")
    else:
        notes.append("Target build skipped (run_target_build=False).")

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
        "version_steps": list(api_diff.version_steps) if api_diff else [],
        "findings_before": reported_before,
        "findings": reported_after,
        "rules": rules_result.to_dict() if rules_result else None,
        "api_diff": api_diff.to_dict() if api_diff else None,
        "target_build": target_build,
        "ai_loop": ai_loop,
        "notes": notes,
    }
