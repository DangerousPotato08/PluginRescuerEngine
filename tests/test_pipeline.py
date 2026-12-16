"""Smoke tests for the pipeline (Stage 1: intake)."""

from pathlib import Path

from plugins_rescuer.pipeline import JobOptions, run_job

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "fixture_a_hello"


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
    assert report["levels_reached"] == []
    assert report["findings_before"] == []
    assert report["findings"] == []
    assert report["rules"] is not None
    assert report["rules"]["commit"]
    assert report["target_build"]["success"] is True
    assert isinstance(report["notes"], list)
