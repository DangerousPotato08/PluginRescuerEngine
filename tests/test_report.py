"""Report stage tests."""

import subprocess
from pathlib import Path

from plugins_rescuer.report import (
    collect_report_diffs,
    exit_code_for_report,
    render_changes_diff,
    summarize_report,
    write_report_files,
)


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
    assert Path(paths["human_checklist"]).is_file()
    assert Path(paths["changes_diff"]).is_file()
    checklist = Path(paths["human_checklist"]).read_text(encoding="utf-8")
    assert "This tool never marks level 5 automatically." in checklist
    assert "- [ ]" in checklist


def test_finding_provenance_uses_ai_fix_only_with_build_proof():
    finding = {
        "file": "A.java",
        "line": 1,
        "category": "legacy_material",
        "severity": "error",
        "symbol": "Material.WOOL",
    }
    accepted = {
        "accepted": True,
        "attempt": 1,
        "file": "A.java",
        "commit": "abc123",
        "model": "test-model",
        "diff": "diff --git a/A.java b/A.java\n",
    }
    report = {
        "status": "target_build_complete",
        "findings_before": [finding],
        "findings_after_rules": [finding],
        "findings_after_ai": [],
        "findings": [],
        "target_build": {"success": True},
        "rules": {"applied_rules": []},
        "ai_loop": {"attempts": [accepted]},
        "version_steps": [],
        "levels_reached": [1, 2],
    }
    summary = summarize_report(report)
    detail = summary["findings_detailed"][0]
    assert detail["outcome"] == "Fixed by the AI"
    assert detail["provenance"]["stage"] == "ai"
    assert "final target build passed" in detail["provenance"]["evidence"]
    assert detail["provenance"]["commit"] == "abc123"


def test_finding_provenance_rejects_unproven_fix():
    finding = {
        "file": "A.java",
        "line": 1,
        "category": "legacy_material",
        "severity": "error",
        "symbol": "Material.WOOL",
    }
    report = {
        "status": "api_diff_complete",
        "findings_before": [finding],
        "findings_after_rules": [finding],
        "findings": [],
        "version_steps": [],
        "levels_reached": [],
    }
    summary = summarize_report(report)
    detail = summary["findings_detailed"][0]
    assert detail["outcome"] == "Unsupported"
    assert detail["provenance"]["stage"] == "none"
    assert "without proven AI or rule evidence" in detail["provenance"]["evidence"][0]


def test_exit_codes_distinguish_success_partial_and_failure():
    success = {
        "status": "server_test_complete",
        "findings_before": [],
        "findings": [],
        "target_build": {"success": True},
        "server_test": {"success": True},
        "version_steps": [],
        "levels_reached": [1, 2, 3, 4],
    }
    partial = {
        "status": "api_diff_complete",
        "findings_before": [],
        "findings": [],
        "version_steps": [],
        "levels_reached": [2],
    }
    failure = {
        "status": "target_build_failed",
        "findings_before": [],
        "findings": [],
        "target_build": {"success": False},
        "version_steps": [],
        "levels_reached": [1],
    }
    no_progress = {
        "status": "api_diff_complete",
        "findings_before": [],
        "findings": [],
        "version_steps": [],
        "levels_reached": [],
    }
    assert exit_code_for_report(success) == 0
    assert exit_code_for_report(partial) == 1
    assert exit_code_for_report(failure) == 2
    assert exit_code_for_report(no_progress) == 2


def test_collect_and_render_diffs(tmp_path: Path):
    work = tmp_path / "work"
    work.mkdir()
    (work / "A.java").write_text("changed\n", encoding="utf-8")
    subprocess.run(["git", "init"], cwd=work, capture_output=True, check=True)
    subprocess.run(["git", "add", "-A"], cwd=work, capture_output=True, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Report Test",
            "-c",
            "user.email=report@example.invalid",
            "commit",
            "-m",
            "rules",
        ],
        cwd=work,
        capture_output=True,
        check=True,
    )
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=work, capture_output=True, text=True, check=True
    ).stdout.strip()
    report = {
        "work_path": str(work),
        "rules": {
            "commit": commit,
            "applied_rules": [{"rule_id": "test-rule", "changed_files": ["A.java"]}],
        },
        "ai_loop": {
            "attempts": [
                {
                    "accepted": True,
                    "attempt": 2,
                    "file": "B.java",
                    "commit": "def456",
                    "diff": "diff --git a/B.java b/B.java\n",
                }
            ]
        },
    }
    diffs = collect_report_diffs(report)
    assert [item["stage"] for item in diffs] == ["rules", "ai"]
    assert "diff --git a/A.java b/A.java" in diffs[0]["patch"]
    report["diffs"] = diffs
    rendered = render_changes_diff(report)
    assert f"# rules commit {commit}" in rendered
    assert "# AI patch 2 for B.java" in rendered
