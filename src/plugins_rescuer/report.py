"""Report stage: render and write pipeline reports."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _finding_outcome(finding: dict[str, Any], target_success: bool) -> str:
    rules = finding.get("rules_applied") or []
    if rules:
        return "Fixed by a rule"
    symbol = str(finding.get("symbol", ""))
    category = str(finding.get("category", ""))
    if category == "server_internals" and symbol.startswith("net.minecraft.server"):
        return "Flagged"
    if not target_success:
        return "Flagged"
    return "Unsupported"


def summarize_report(report: dict[str, Any]) -> dict[str, Any]:
    findings = list(report.get("findings") or [])
    target_success = bool((report.get("target_build") or {}).get("success"))
    outcomes = {"Fixed by a rule": 0, "Fixed by the AI": 0, "Flagged": 0, "Unsupported": 0}
    detailed: list[dict[str, Any]] = []
    for finding in findings:
        outcome = _finding_outcome(finding, target_success)
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
        item = dict(finding)
        item["outcome"] = outcome
        detailed.append(item)

    ai = report.get("ai_loop") or {}
    ai_applied = int(ai.get("applied_count") or (1 if ai.get("applied") else 0))
    if ai_applied:
        # conservative: mark none automatically as AI-fixed without per-finding proof
        pass

    steps = list(report.get("version_steps") or [])
    coverage = "n/a"
    if steps:
        labels = {str(step.get("coverage")) for step in steps}
        if labels == {"tested"}:
            coverage = "tested"
        elif "untested" in labels:
            coverage = "contains untested steps"
        else:
            coverage = "partly tested"

    levels = list(report.get("levels_reached") or [])
    highest = max(levels) if levels else 0
    return {
        "findings_total": len(findings),
        "outcomes": outcomes,
        "findings_detailed": detailed,
        "coverage_summary": coverage,
        "highest_level": highest,
        "ai_cost_usd": ai.get("total_cost_usd"),
        "ai_applied": bool(ai.get("applied")),
    }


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
        lines.append("")
    notes = list(report.get("notes") or [])
    if notes:
        lines.extend(["## Notes", ""])
        for note in notes:
            lines.append(f"- {note}")
        lines.append("")
    lines.append("<!-- plugins-rescuer-report -->")
    lines.append("")
    return "\n".join(lines)


def write_report_files(report: dict[str, Any], out_dir: str | Path) -> dict[str, str]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    findings_path = out / "findings.json"
    report_json_path = out / "report.json"
    report_md_path = out / "report.md"
    findings_payload = {
        "findings_before": report.get("findings_before", []),
        "findings": report.get("findings", []),
    }
    findings_path.write_text(
        json.dumps(findings_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    enriched = dict(report)
    enriched["report_summary"] = summarize_report(report)
    report_json_path.write_text(
        json.dumps(enriched, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    report_md_path.write_text(render_report_markdown(report), encoding="utf-8")
    return {
        "findings_json": str(findings_path),
        "report_json": str(report_json_path),
        "report_md": str(report_md_path),
    }
