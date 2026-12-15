"""Smoke tests for the Stage 0 pipeline skeleton."""

from plugins_rescuer.pipeline import JobOptions, run_job


def test_run_job_returns_report():
    report = run_job(JobOptions("spigot", "1.12.2", "26.1.2", "./my-plugin"))
    assert report["status"] == "not_implemented"
    assert report["platform"] == "spigot"
    assert report["from"] == "1.12.2"
    assert report["to"] == "26.1.2"
    assert report["levels_reached"] == []
    assert isinstance(report["notes"], list)
