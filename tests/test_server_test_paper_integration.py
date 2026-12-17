"""Integration test for Stage 8 server test with real Paper 26.1.2.

Run only by hand when Docker is running and internet access is available:
    pytest -m paper_integration tests/test_server_test_paper_integration.py -q
"""

from __future__ import annotations

from pathlib import Path

import pytest

from plugins_rescuer.build import docker_available
from plugins_rescuer.pipeline import JobOptions, run_job

pytestmark = [
    pytest.mark.paper_integration,
    pytest.mark.skipif(not docker_available(), reason="Docker daemon not available"),
]

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "fixture_a_hello"


def test_real_paper_2612_loads_fixture_a(tmp_path: Path):
    report = run_job(
        JobOptions(
            "spigot",
            "1.12.2",
            "26.1.2",
            str(FIXTURE),
            str(tmp_path / "work"),
            run_server_test=True,
            paper_cache_dir=str(tmp_path / "paper-cache"),
            server_test_timeout_seconds=300,
        )
    )
    server_test = report["server_test"]
    assert report["status"] in {"server_test_complete", "server_test_failed"}
    assert server_test["paper_url"]
    assert server_test["plugin_enabled"] is True
    assert server_test["plugin_exceptions"] == []
    assert 3 in report["levels_reached"]
    if server_test.get("command_failures"):
        # Safety net: only allow non-plugin console-environment failures (see server_test.py).
        assert server_test.get("environment_command_failures")
        assert not server_test.get("plugin_command_failures")
    else:
        assert 4 in report["levels_reached"]
