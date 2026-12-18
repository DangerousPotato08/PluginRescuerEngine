from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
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
    run_server_test: bool = False
    server_jar_path: str | None = None
    paper_cache_dir: str | None = None
    server_test_timeout_seconds: int = 120
    run_report: bool = True
    report_dir: str | None = None


def run_job(options: JobOptions) -> dict:
    """Run the upgrade pipeline and return a report dict."""
    from plugins_rescuer.ai_loop import run_ai_fix_loop
    from plugins_rescuer.api_diff import analyze_api_differences
    from plugins_rescuer.build import (
        build_maven_in_docker,
        build_target_with_paper,
        docker_available,
        java_for_source,
    )
    from plugins_rescuer.intake import run_intake
    from plugins_rescuer.report import collect_report_diffs, summarize_report, write_report_files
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
    server_test = None
    findings_after_ai: list[dict] | None = None
    levels_reached: list[int] = []

    if not reported_after:
        levels_reached.append(2)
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
                if result.success:
                    levels_reached.append(1)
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
                        if target_build.get("success") and 1 not in levels_reached:
                            levels_reached.append(1)
                        notes.append(
                            f"AI loop stopped: {ai_loop.get('stopped_reason')} "
                            f"(applied={ai_loop.get('applied')}, "
                            f"cost_usd={ai_loop.get('total_cost_usd')})."
                        )
                        if ai_loop.get("applied"):
                            final_scan = scan_project(intake.work_path)
                            if options.run_api_diff:
                                final_diff = analyze_api_differences(
                                    findings_before,
                                    final_scan,
                                    options.source_version,
                                    options.target_version,
                                )
                                findings_after_ai = list(final_diff.findings_after)
                            else:
                                findings_after_ai = [item.to_dict() for item in final_scan]
                            if not findings_after_ai and 2 not in levels_reached:
                                levels_reached.append(2)
                            notes.append("Rescanned the work copy after AI patches.")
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

    if options.run_server_test and status != "target_build_complete":
        notes.append("Server test skipped because the target build did not succeed.")
    elif options.run_server_test:
        if not docker_available():
            notes.append("Docker daemon not available; server test skipped.")
            status = "server_test_skipped"
        else:
            from plugins_rescuer.server_test import ensure_paper_server_jar, run_server_test

            server_jar = options.server_jar_path
            paper_download = None
            try:
                if not server_jar:
                    cache_dir = (
                        Path(options.paper_cache_dir)
                        if options.paper_cache_dir
                        else Path(intake.work_path) / ".paper-cache"
                    )
                    paper_download = ensure_paper_server_jar(options.target_version, cache_dir)
                    server_jar = paper_download["jar_path"]
                plugin_jar = target_build.get("jar_path") if target_build else None
                if not plugin_jar:
                    raise ValueError("Target build did not produce a plugin jar for server test.")
                result = run_server_test(
                    server_jar=server_jar,
                    plugin_jar=plugin_jar,
                    plugin_name=(intake.plugin_yml or {}).get("name") or "plugin",
                    commands=list((intake.plugin_yml or {}).get("commands") or []),
                    work_dir=Path(intake.work_path) / ".server-test",
                    java_version=java_for_source(options.target_version),
                    timeout_seconds=options.server_test_timeout_seconds,
                )
                server_test = result.to_dict()
                if paper_download:
                    server_test["paper_download"] = paper_download
                    server_test["paper_url"] = paper_download.get("url")
                    server_test["paper_jar"] = paper_download.get("jar_path")
                for level in result.levels_reached:
                    if level not in levels_reached:
                        levels_reached.append(level)
                status = "server_test_complete" if result.success else "server_test_failed"
                notes.append(
                    f"Server test {'passed' if result.success else 'failed'} "
                    f"(levels={list(result.levels_reached)})."
                )
                if result.error and not result.success:
                    notes.append(result.error)
            except Exception as exc:  # noqa: BLE001
                server_test = {"success": False, "error": str(exc)}
                status = "server_test_failed"
                notes.append(f"Server test could not run: {exc}")
    elif options.server_jar_path or options.paper_cache_dir:
        notes.append("Server test inputs were provided but run_server_test=False.")

    diffs = collect_report_diffs(
        {
            "work_path": intake.work_path,
            "rules": rules_result.to_dict() if rules_result else None,
            "ai_loop": ai_loop,
        }
    )
    report = {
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
        "levels_reached": sorted(set(levels_reached)),
        "version_steps": list(api_diff.version_steps) if api_diff else [],
        "findings_before": reported_before,
        "findings_after_rules": reported_after,
        "findings_after_ai": findings_after_ai,
        "findings": findings_after_ai if findings_after_ai is not None else reported_after,
        "diffs": diffs,
        "rules": rules_result.to_dict() if rules_result else None,

        "api_diff": api_diff.to_dict() if api_diff else None,
        "target_build": target_build,
        "ai_loop": ai_loop,
        "server_test": server_test,
        "notes": notes,
        "report_files": None,
    }
    if options.run_report:
        report_dir = Path(options.report_dir) if options.report_dir else Path(intake.work_path)
        report["report_files"] = write_report_files(report, report_dir)
        report["report_summary"] = summarize_report(report)
        notes.append(f"Report written to {report_dir}.")

    else:
        notes.append("Report generation skipped (run_report=False).")
    return report
