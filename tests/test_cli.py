"""CLI tests."""

import json
import os
import subprocess
import sys
from pathlib import Path

from plugins_rescuer.build import docker_available
from plugins_rescuer.cli.main import main

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def run_cli(args):
    # capture stdout/stderr by calling main directly where possible; use subprocess for exit codes
    cmd = [sys.executable, "-m", "plugins_rescuer.cli.main"] + args
    env = os.environ.copy()
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + existing if existing else "")
    return subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=ROOT)


def test_help_exits_zero():
    res = run_cli(["--help"])
    assert res.returncode == 0
    assert "--platform" in res.stdout
    assert "--from" in res.stdout
    assert "--to" in res.stdout


def test_accepts_valid_flags(tmp_path):
    fixture = ROOT / "tests" / "fixtures" / "fixture_a_hello"
    work_dir = tmp_path / "work"
    res = run_cli(
        [
            "--platform",
            "spigot",
            "--from",
            "1.12.2",
            "--to",
            "26.1.2",
            str(fixture),
            "--work-dir",
            str(work_dir),
        ]
    )
    assert res.returncode == 0, res.stderr
    report = json.loads(res.stdout)
    assert report["platform"] == "spigot"
    assert report["from"] == "1.12.2"
    assert report["to"] == "26.1.2"
    assert report["project_path"] == str(fixture.resolve())
    assert report["work_path"] == str(work_dir.resolve())
    assert report["status"] == (
        "target_build_complete" if docker_available() else "api_diff_complete"
    )
    assert report["version_steps"]
    assert report["api_diff"] is not None
    assert report["build_system"] == "maven"



def test_rejects_bad_platform():
    res = run_cli(["--platform", "forge", "--from", "1.12.2", "--to", "26.1.2", "./my-plugin"])
    assert res.returncode != 0
    combined = (res.stdout + res.stderr).lower()
    assert "invalid choice" in combined or "forge" in combined


def test_rejects_source_below_minimum():
    res = run_cli(["--platform", "spigot", "--from", "1.8.8", "--to", "1.12.2", "./my-plugin"])
    assert res.returncode != 0
    combined = res.stdout + res.stderr
    assert "1.12.2" in combined
    assert "below minimum" in combined.lower()


def test_rejects_target_not_newer():
    res = run_cli(["--platform", "spigot", "--from", "1.12.2", "--to", "1.12.2", "./my-plugin"])
    assert res.returncode != 0
    combined = (res.stdout + res.stderr).lower()
    assert "newer" in combined


def test_rejects_target_without_paper_api():
    res = run_cli(["--platform", "spigot", "--from", "1.12.2", "--to", "26.1", "./my-plugin"])
    assert res.returncode != 0
    combined = (res.stdout + res.stderr).lower()
    assert "paper api" in combined


def test_main_callable_returns_int(tmp_path):
    # direct call path (used as thin wrapper)
    fixture = ROOT / "tests" / "fixtures" / "fixture_a_hello"
    rc = main(
        [
            "--platform",
            "bukkit",
            "--from",
            "1.12.2",
            "--to",
            "26.1.2",
            str(fixture),
            "--work-dir",
            str(tmp_path / "work"),
        ]
    )
    assert rc == 0
