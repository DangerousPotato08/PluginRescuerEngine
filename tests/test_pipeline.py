"""Smoke tests for the pipeline (Stage 1: intake)."""

from pathlib import Path

import pytest

from plugins_rescuer.build import docker_available
from plugins_rescuer.pipeline import JobOptions, run_job

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "fixture_a_hello"


@pytest.mark.skipif(not docker_available(), reason="Docker daemon not available")
def test_run_job_returns_report(tmp_path):
    work_dir = tmp_path / "work"
    report = run_job(JobOptions("spigot", "1.12.2", "26.1.2", str(FIXTURE), str(work_dir)))
    assert report["status"] == "target_build_complete"
    assert report["platform"] == "spigot"
    assert report["from"] == "1.12.2"
    assert report["to"] == "26.1.2"
    assert report["project_path"] == str(FIXTURE.resolve())
    assert report["work_path"] == str(work_dir.resolve())
    assert report["build_system"] == "maven"
    assert report["plugin_yml"]["name"] == "FixtureAHello"
    assert 1 in report["levels_reached"]
    assert 2 in report["levels_reached"]
    assert report["version_steps"]
    assert report["findings_before"] == []
    assert report["findings"] == []
    assert report["api_diff"] is not None
    assert report["api_diff"]["source_modified"] is False
    assert report["rules"] is not None
    assert report["rules"]["commit"]
    assert report["target_build"]["success"] is True
    assert isinstance(report["notes"], list)


def test_api_diff_can_be_skipped(tmp_path):
    work_dir = tmp_path / "work"
    report = run_job(
        JobOptions(
            "spigot",
            "1.12.2",
            "26.1.2",
            str(FIXTURE),
            str(work_dir),
            run_target_build=False,
            run_api_diff=False,
        )
    )
    assert report["api_diff"] is None
    assert report["version_steps"] == []
    assert any("API differences skipped" in note for note in report["notes"])
