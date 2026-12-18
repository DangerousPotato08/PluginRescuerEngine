"""Stage 6 API difference tests."""

import shutil
from pathlib import Path

import pytest

from plugins_rescuer.api_diff import (
    analyze_api_differences,
    build_version_steps,
    load_api_differences,
    plan_version_steps,
    validate_api_differences,
)
from plugins_rescuer.scan import scan_project

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_shipped_api_differences_validate():
    differences = load_api_differences()
    assert len(differences) == 4
    assert {item.id for item in differences} == {
        "legacy-material-flattening",
        "version-string-parsing",
        "versioned-server-internals",
        "paper-target-metadata-26-1-2",
    }


def test_validate_api_differences_rejects_unknown_category():
    raw = {
        "schema_version": 1,
        "entries": [
            {
                "id": "bad-entry",
                "from": "1.12.2",
                "to": "1.13",
                "categories": ["not_a_category"],
                "symbols": ["Example.SYMBOL"],
                "summary": "Summary.",
                "replacement": "Replacement.",
                "source": "Test.",
            }
        ],
    }
    with pytest.raises(ValueError, match="unknown categories"):
        validate_api_differences(raw)


def test_plan_version_steps_uses_paper_api_releases_only():
    steps = plan_version_steps("1.12.2", "1.17.1")
    assert steps[0] == "1.12.2"
    assert "1.16" not in steps
    assert "1.16.1" in steps
    assert steps[-1] == "1.17.1"


def test_build_version_steps_labels_coverage():
    steps = build_version_steps("1.12.2", "1.13.1")
    assert steps[0] == {"from": "1.12.2", "to": "1.13", "coverage": "tested"}
    assert steps[1]["coverage"] in {"partly tested", "untested"}


def test_build_version_steps_labels_untested_hops():
    steps = build_version_steps("26.2", "26.4")
    assert list(steps) == [
        {"from": "26.2", "to": "26.3", "coverage": "untested"},
        {"from": "26.3", "to": "26.4", "coverage": "untested"},
    ]


def test_material_findings_get_flattening_note():
    findings = tuple(scan_project(FIXTURES / "fixture_b_materials"))
    result = analyze_api_differences(findings, findings, "1.12.2", "26.1.2")
    material = next(item for item in result.findings_after if item["category"] == "legacy_material")
    assert any(
        note["id"] == "legacy-material-flattening"
        for note in material["api_differences"]
    )


def test_internals_findings_get_internals_note():
    findings = tuple(scan_project(FIXTURES / "fixture_c_internals"))
    result = analyze_api_differences(findings, findings, "1.12.2", "26.1.2")
    internals = next(
        item for item in result.findings_after if item["category"] == "server_internals"
    )
    assert any(
        note["id"] == "versioned-server-internals"
        for note in internals["api_differences"]
    )


def test_analyze_api_differences_does_not_modify_source(tmp_path):
    root = tmp_path / "fixture_b_materials"
    shutil.copytree(FIXTURES / "fixture_b_materials", root)
    before = {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }
    findings = tuple(scan_project(root))
    analyze_api_differences(findings, findings, "1.12.2", "26.1.2")
    after = {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }
    assert after == before
