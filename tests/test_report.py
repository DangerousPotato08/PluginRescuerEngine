"""Report stage tests."""

from pathlib import Path

from plugins_rescuer.report import summarize_report, write_report_files


def test_report_summary_counts_outcomes():
    report = {
        "status": "target_build_failed",
        "findings": [
            {
                "file": "A.java", "line": 1, "category": "legacy_material",
                "severity": "warning", "symbol": "Material.WOOL",
                "rules_applied": ["legacy-material-data"],
            },
            {
                "file": "B.java", "line": 2, "category": "server_internals",
                "severity": "error", "symbol": "net.minecraft.server.Foo",
            },
        ],
        "target_build": {"success": False},
        "version_steps": [{"from": "1.12.2", "to": "1.13", "coverage": "tested"}],
        "levels_reached": [2],
    }
    summary = summarize_report(report)
    assert summary["outcomes"]["Fixed by a rule"] == 1
    assert summary["outcomes"]["Flagged"] == 1
    assert summary["highest_level"] == 2
    assert summary["coverage_summary"] == "tested"


def test_write_report_files_creates_outputs(tmp_path: Path):
    report = {
        "status": "api_diff_complete",
        "platform": "spigot",
        "from": "1.12.2",
        "to": "26.1.2",
        "project_path": "x",
        "findings_before": [],
        "findings": [],
        "version_steps": [],
        "levels_reached": [2],
        "notes": ["ok"],
    }
    paths = write_report_files(report, tmp_path)
    assert Path(paths["report_md"]).is_file()
    assert Path(paths["report_json"]).is_file()
    assert Path(paths["findings_json"]).is_file()
    md = Path(paths["report_md"]).read_text(encoding="utf-8")
    assert "# Plugins Rescuer report" in md
    assert "Success level reached" in md
