"""Smoke run: intake on fixture A."""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from plugins_rescuer.build import docker_available  # noqa: E402
from plugins_rescuer.pipeline import JobOptions, run_job  # noqa: E402

fixture = ROOT / "tests" / "fixtures" / "fixture_a_hello"
work = Path(tempfile.mkdtemp()) / "work"
try:
    report = run_job(
        JobOptions("spigot", "1.12.2", "26.1.2", str(fixture), str(work), run_baseline=False)
    )
    assert report["build_system"] == "maven"
    assert report["plugin_yml"]["name"] == "FixtureAHello"
    assert report["version_steps"]
    assert report["api_diff"]["source_modified"] is False
    if docker_available():
        assert report["status"] == "target_build_complete"
        assert report["target_build"]["success"] is True
        print("smoke ok:", report["status"])
    else:
        assert report["status"] == "api_diff_complete"
        assert report["target_build"] is None
        print("smoke ok (docker unavailable, target build skipped):", report["status"])
finally:
    shutil.rmtree(work.parent, ignore_errors=True)
