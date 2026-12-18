"""Golden end-to-end report tests."""

import json
from pathlib import Path

import pytest

from plugins_rescuer.pipeline import JobOptions, run_job

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURE_NAMES = ("fixture_a_hello", "fixture_b_materials", "fixture_c_internals")


def _golden_payload(report: dict) -> dict:
    summary = report["report_summary"]
    return {
        "status": report["status"],
        "levels_reached": report["levels_reached"],
        "highest_level": summary["highest_level"],
        "version_step_count": len(report["version_steps"]),
        "coverage_counts": summary["coverage_counts"],
        "coverage_summary": summary["coverage_summary"],
        "outcomes": summary["outcomes"],
        "findings": [
            {
                "file": item["file"],
                "line": item["line"],
                "category": item["category"],
                "symbol": item["symbol"],
                "outcome": item["outcome"],
                "stage": item["provenance"]["stage"],
                "evidence": item["provenance"]["evidence"],
            }
            for item in summary["findings_detailed"]
        ],
        "diff_stages": [item["stage"] for item in report["diffs"]],
        "diff_files": [
            item.get("files") for item in report["diffs"] if item["stage"] == "rules"
        ],
        "report_files": sorted(Path(path).name for path in report["report_files"].values()),
    }


@pytest.mark.parametrize("fixture", FIXTURE_NAMES)
def test_golden_report_matches_fixture(fixture, tmp_path):
    source = FIXTURES / fixture
    report = run_job(
        JobOptions(
            "spigot",
            "1.12.2",
            "26.1.2",
            str(source),
            work_dir=str(tmp_path / "work"),
            run_target_build=False,
            report_dir=str(tmp_path / "report"),
        )
    )
    expected = json.loads((source / "expected_report.json").read_text(encoding="utf-8"))
    assert _golden_payload(report) == expected

    report_dir = tmp_path / "report"
    report_json = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert report_json["report_summary"] == report["report_summary"]

    markdown = (report_dir / "report.md").read_text(encoding="utf-8")
    assert "# Plugins Rescuer report" in markdown
    assert "## Findings" in markdown
    assert "## Version steps" in markdown
    assert "## Diffs" in markdown
    assert "## Human verification" in markdown
    assert "Full unified diffs are in `changes.diff`." in markdown
    assert "<!-- plugins-rescuer-report -->" in markdown

    findings_json = json.loads((report_dir / "findings.json").read_text(encoding="utf-8"))
    assert findings_json["findings_detailed"] == report["report_summary"]["findings_detailed"]

    checklist = (report_dir / "human_checklist.md").read_text(encoding="utf-8")
    assert "- [ ]" in checklist
    assert "- [x]" not in checklist
    assert "Level 5 is reached only after a person completes every item below." in checklist
    assert "This tool never marks level 5 automatically." in checklist

    changes = (report_dir / "changes.diff").read_text(encoding="utf-8")
    assert "# rules commit" in changes
    assert "diff --git" in changes
