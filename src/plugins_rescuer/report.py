"""Report stage: render and write pipeline reports."""

from __future__ import annotations

import json
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

OUTCOMES = ("Fixed by a rule", "Fixed by the AI", "Flagged", "Unsupported")

HUMAN_CHECKLIST_ITEMS = (
    "Play the converted plugin on a test server and confirm normal gameplay is unchanged.",
    "Exercise every command and permission from plugin.yml with a real player account.",
    "Check configuration, saved data and item stacks created by the original plugin.",
    "Review every diff in changes.diff, especially any AI patch.",
    "Investigate every finding marked Flagged or Unsupported before deployment.",
    "Confirm required plugins and external services still work on the target version.",
    "Back up worlds and configuration, then deploy to a staging server first.",
)


def _identity(item: dict[str, Any]) -> tuple[str, str, str]:
    return (
        str(item.get("file", "")),
        str(item.get("category", "")),
        str(item.get("symbol", "")),
    )


def _target_success(report: dict[str, Any]) -> bool:
    return bool((report.get("target_build") or {}).get("success"))


def _target_failed(report: dict[str, Any]) -> bool:
    status = str(report.get("status", ""))
    target = report.get("target_build")
    return status.endswith("_failed") or (target is not None and not target.get("success"))


def _changed_files_by_rule(report: dict[str, Any]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    applied = (report.get("rules") or {}).get("applied_rules") or []
    for rule in applied:
        rule_id = str(rule.get("rule_id", ""))
        for path in rule.get("changed_files") or []:
            result.setdefault(str(path), []).append(rule_id)
    return result


def _accepted_ai_by_file(report: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    attempts = (report.get("ai_loop") or {}).get("attempts") or []
    for attempt in attempts:
        if not attempt.get("accepted"):
            continue
        result.setdefault(str(attempt.get("file", "")), []).append(attempt)
    return result


def _build_detailed_findings(report: dict[str, Any]) -> list[dict[str, Any]]:
    before = list(report.get("findings_before") or [])
    after_ai = report.get("findings_after_ai")
    if after_ai is not None:
        final = list(after_ai)
    else:
        final = list(report.get("findings") or [])
    after_rules = list(report.get("findings_after_rules") or final)
    rule_changes = _changed_files_by_rule(report)
    ai_changes = _accepted_ai_by_file(report)
    build_ok = _target_success(report)
    build_failed = _target_failed(report)
    final_counts = Counter(_identity(item) for item in final)
    after_rules_counts = Counter(_identity(item) for item in after_rules)
    detailed: list[dict[str, Any]] = []

    if before:
        for item in before:
            key = _identity(item)
            file_name = str(item.get("file", ""))
            rules = rule_changes.get(file_name, [])
            attempts = ai_changes.get(file_name, [])
            detail = dict(item)
            evidence: list[str] = []
            if final_counts[key] > 0:
                final_counts[key] -= 1
                flagged_rules = [rule_id for rule_id in rules if "flag" in rule_id]
                if flagged_rules:
                    outcome = "Flagged"
                    evidence.append(
                        f"rule {flagged_rules[0]} flagged {file_name} for human review"
                    )
                elif item.get("category") == "server_internals" and str(
                    item.get("symbol", "")
                ).startswith("net.minecraft.server"):
                    outcome = "Flagged"
                    evidence.append("versioned server internals are unsupported on Paper 26.1.2")
                elif build_failed:
                    outcome = "Flagged"
                    evidence.append("target build failed before the finding could be verified")
                else:
                    outcome = "Unsupported"
                    evidence.append("finding remained after the final checks")
                provenance = {"stage": "none", "evidence": evidence}
            else:
                if after_rules_counts[key] > 0:
                    after_rules_counts[key] -= 1
                    if attempts and build_ok:
                        attempt = attempts[0]
                        outcome = "Fixed by the AI"
                        evidence.append(
                            f"AI attempt {attempt.get('attempt')} patched {file_name}"
                        )
                        evidence.append("final target build passed")
                        provenance = {
                            "stage": "ai",
                            "evidence": evidence,
                            "commit": attempt.get("commit"),
                            "model": attempt.get("model"),
                        }
                    else:
                        outcome = "Unsupported"
                        evidence.append("finding disappeared without proven AI or rule evidence")
                        provenance = {"stage": "none", "evidence": evidence}
                elif rules:
                    outcome = "Fixed by a rule"
                    evidence.append(f"rules changed {file_name}: {', '.join(rules)}")
                    provenance = {"stage": "rules", "evidence": evidence}
                elif attempts and build_ok:
                    attempt = attempts[0]
                    outcome = "Fixed by the AI"
                    evidence.append(f"AI attempt {attempt.get('attempt')} patched {file_name}")
                    evidence.append("final target build passed")
                    provenance = {
                        "stage": "ai",
                        "evidence": evidence,
                        "commit": attempt.get("commit"),
                        "model": attempt.get("model"),
                    }
                else:
                    outcome = "Unsupported"
                    evidence.append("finding disappeared without a recorded fix")
                    provenance = {"stage": "none", "evidence": evidence}
            detail["outcome"] = outcome
            detail["provenance"] = provenance
            detailed.append(detail)
        return detailed

    for item in final:
        detail = dict(item)
        rules_applied = item.get("rules_applied") or []
        evidence: list[str] = []
        if rules_applied:
            outcome = "Fixed by a rule"
            evidence.append(f"rules applied: {', '.join(map(str, rules_applied))}")
            stage = "rules"
        elif item.get("category") == "server_internals" and str(
            item.get("symbol", "")
        ).startswith("net.minecraft.server"):
            outcome = "Flagged"
            evidence.append("versioned server internals need a person")
            stage = "none"
        elif not build_ok:
            outcome = "Flagged"
            evidence.append("target build did not pass")
            stage = "none"
        else:
            outcome = "Unsupported"
            evidence.append("no proven fix recorded")
            stage = "none"
        detail["outcome"] = outcome
        detail["provenance"] = {"stage": stage, "evidence": evidence}
        detailed.append(detail)
    return detailed


def summarize_report(report: dict[str, Any]) -> dict[str, Any]:
    detailed = _build_detailed_findings(report)
    outcomes = {name: 0 for name in OUTCOMES}
    for item in detailed:
        outcomes[item["outcome"]] = outcomes.get(item["outcome"], 0) + 1

    steps = list(report.get("version_steps") or [])
    coverage_counts = {"tested": 0, "partly tested": 0, "untested": 0}
    for step in steps:
        label = str(step.get("coverage"))
        if label in coverage_counts:
            coverage_counts[label] += 1
    coverage = "n/a"
    if steps:
        if coverage_counts["tested"] == len(steps):
            coverage = "tested"
        elif coverage_counts["untested"]:
            coverage = "contains untested steps"
        else:
            coverage = "partly tested"

    levels = list(report.get("levels_reached") or [])
    ai = report.get("ai_loop") or {}
    return {
        "findings_total": len(detailed),
        "outcomes": outcomes,
        "findings_detailed": detailed,
        "coverage_summary": coverage,
        "coverage_counts": coverage_counts,
        "highest_level": max(levels) if levels else 0,
        "ai_cost_usd": ai.get("total_cost_usd"),
        "ai_applied": bool(ai.get("applied")),
        "human_checklist_required": True,
    }


def _git_show(work_path: str | None, commit: str) -> str:
    if not work_path:
        return ""
    try:
        result = subprocess.run(
            [
                "git",
                "show",
                "--format=",
                "--no-ext-diff",
                "--no-color",
                commit,
            ],
            cwd=Path(work_path),
            capture_output=True,
            text=True,
            check=False,
        )
    except (FileNotFoundError, OSError):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout


def collect_report_diffs(report: dict[str, Any]) -> list[dict[str, Any]]:
    diffs: list[dict[str, Any]] = []
    rules = report.get("rules") or {}
    commit = rules.get("commit")
    if commit:
        patch = _git_show(report.get("work_path"), str(commit))
        if patch:
            files = sorted(
                {
                    str(path)
                    for rule in rules.get("applied_rules") or []
                    for path in rule.get("changed_files") or []
                }
            )
            diffs.append(
                {"stage": "rules", "commit": commit, "files": files, "patch": patch}
            )
    attempts = (report.get("ai_loop") or {}).get("attempts") or []
    for attempt in attempts:
        if not attempt.get("accepted"):
            continue
        diffs.append(
            {
                "stage": "ai",
                "file": attempt.get("file"),
                "attempt": attempt.get("attempt"),
                "commit": attempt.get("commit"),
                "patch": attempt.get("diff", ""),
            }
        )
    return diffs


def render_changes_diff(report: dict[str, Any]) -> str:
    blocks: list[str] = []
    for diff in report.get("diffs") or []:
        if diff.get("stage") == "rules":
            label = f"rules commit {diff.get('commit')}"
        else:
            label = f"AI patch {diff.get('attempt')} for {diff.get('file')}"
        patch = str(diff.get("patch", "")).rstrip()
        if patch:
            blocks.append(f"# {label}\n{patch}")
    if not blocks:
        return "# No source changes were recorded.\n"
    return "\n\n".join(blocks) + "\n"


def render_human_checklist(report: dict[str, Any]) -> str:
    lines = [
        "# Human verification checklist",
        "",
        f"- Plugin/project: `{report.get('project_path', '')}`",
        f"- Status: {report.get('status', '')}",
        f"- Automatic level reached: {summarize_report(report)['highest_level']}",
        "",
        "Level 5 is reached only after a person completes every item below.",
        "This tool never marks level 5 automatically.",
        "",
    ]
    lines.extend(f"- [ ] {item}" for item in HUMAN_CHECKLIST_ITEMS)
    lines.append("")
    return "\n".join(lines)


def render_report_markdown(report: dict[str, Any]) -> str:
    summary = summarize_report(report)
    lines = [
        "# Plugins Rescuer report",
        "",
        f"- Plugin/project: `{report.get('project_path', '')}`",
        f"- Platform: {report.get('platform', '')}",
        f"- From: {report.get('from', '')}",
        f"- To: {report.get('to', '')}",
        f"- Status: {report.get('status', '')}",
        f"- Success level reached: {summary['highest_level']}",
        f"- Coverage: {summary['coverage_summary']}",
        "",
        "## Findings",
        "",
        f"- Total: {summary['findings_total']}",
        f"- Fixed by a rule: {summary['outcomes']['Fixed by a rule']}",
        f"- Fixed by the AI: {summary['outcomes']['Fixed by the AI']}",
        f"- Flagged: {summary['outcomes']['Flagged']}",
        f"- Unsupported: {summary['outcomes']['Unsupported']}",
        "",
    ]
    if summary["ai_cost_usd"] is not None:
        lines.extend([f"- AI cost (USD): {summary['ai_cost_usd']}", ""])
    steps = list(report.get("version_steps") or [])
    if steps:
        lines.extend(["## Version steps", ""])
        for step in steps:
            lines.append(f"- {step.get('from')} -> {step.get('to')}: {step.get('coverage')}")
        lines.append("")
    findings = summary["findings_detailed"]
    if findings:
        lines.extend(["## Finding details", ""])
        for finding in findings:
            lines.append(
                f"- [{finding.get('severity')}] {finding.get('file')}:{finding.get('line')} "
                f"{finding.get('category')} `{finding.get('symbol')}` - {finding.get('outcome')}"
            )
            provenance = finding.get("provenance") or {}
            for evidence in provenance.get("evidence") or []:
                lines.append(f"  - Evidence: {evidence}")
        lines.append("")
    diffs = list(report.get("diffs") or [])
    lines.extend(["## Diffs", ""])
    if diffs:
        for diff in diffs:
            if diff.get("stage") == "rules":
                lines.append(f"- Rules: commit `{diff.get('commit')}`")
            else:
                lines.append(
                    f"- AI: attempt {diff.get('attempt')} for `{diff.get('file')}` "
                    f"(commit `{diff.get('commit')}`)"
                )
        lines.append("")
        lines.append("Full unified diffs are in `changes.diff`.")
    else:
        lines.append("- No source changes were recorded.")
    lines.append("")
    lines.extend(["## Human verification", "", "- [ ] Checklist: `human_checklist.md`", ""])
    notes = list(report.get("notes") or [])
    if notes:
        lines.extend(["## Notes", ""])
        for note in notes:
            lines.append(f"- {note}")
        lines.append("")
    lines.append("<!-- plugins-rescuer-report -->")
    lines.append("")
    return "\n".join(lines)


def exit_code_for_report(report: dict[str, Any]) -> int:
    status = str(report.get("status", ""))
    if status.endswith("_failed") or status == "error":
        return 2
    if (report.get("target_build") or {}).get("success") is False:
        return 2
    if (report.get("server_test") or {}).get("success") is False:
        return 2
    summary = report.get("report_summary") or summarize_report(report)
    if summary["highest_level"] >= 4 and not (
        summary["outcomes"]["Flagged"] or summary["outcomes"]["Unsupported"]
    ):
        return 0
    if summary["highest_level"] >= 1 or summary["findings_total"]:
        return 1
    return 2


def write_report_files(report: dict[str, Any], out_dir: str | Path) -> dict[str, str]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    summary = summarize_report(report)
    findings_path = out / "findings.json"
    report_json_path = out / "report.json"
    report_md_path = out / "report.md"
    checklist_path = out / "human_checklist.md"
    changes_path = out / "changes.diff"
    findings_payload = {
        "findings_before": report.get("findings_before", []),
        "findings_after_rules": report.get("findings_after_rules", report.get("findings", [])),
        "findings_after_ai": report.get("findings_after_ai"),
        "findings": report.get("findings", []),
        "findings_detailed": summary["findings_detailed"],
    }
    findings_path.write_text(
        json.dumps(findings_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    enriched = dict(report)
    enriched["report_summary"] = summary
    report_json_path.write_text(
        json.dumps(enriched, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    report_md_path.write_text(render_report_markdown(report), encoding="utf-8")
    checklist_path.write_text(render_human_checklist(report), encoding="utf-8")
    changes_path.write_text(render_changes_diff(report), encoding="utf-8")
    return {
        "findings_json": str(findings_path),
        "report_json": str(report_json_path),
        "report_md": str(report_md_path),
        "human_checklist": str(checklist_path),
        "changes_diff": str(changes_path),
    }
