"""Scanner tests against golden fixture findings."""

import json
from pathlib import Path

import pytest

from plugins_rescuer.scan import scan_java_source, scan_project

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURE_NAMES = ["fixture_a_hello", "fixture_b_materials", "fixture_c_internals"]


def _load_expected(name: str) -> list[dict]:
    data = json.loads((FIXTURES / name / "expected_findings.json").read_text(encoding="utf-8"))
    return data["findings"]


@pytest.mark.parametrize("fixture", FIXTURE_NAMES)
def test_scan_matches_golden(fixture):
    expected = _load_expected(fixture)
    got = [f.to_dict() for f in scan_project(FIXTURES / fixture)]
    assert got == expected


def test_fixture_a_produces_zero_findings():
    assert scan_project(FIXTURES / "fixture_a_hello") == []


def test_unparseable_file_reported_and_scan_continues(tmp_path):
    src = tmp_path / "src" / "main" / "java" / "com" / "ex"
    src.mkdir(parents=True)
    bad = src / "Bad.java"
    bad.write_text("package com.ex; public class Bad { public void x( { ", encoding="utf-8")
    good = src / "Good.java"
    good.write_text(
        "package com.ex;\n"
        "import net.minecraft.server.v1_12_R1.MinecraftServer;\n"
        "public class Good { }\n",
        encoding="utf-8",
    )
    findings = scan_project(tmp_path)
    categories = [(f.file, f.category, f.symbol) for f in findings]
    assert ("src/main/java/com/ex/Bad.java", "parse_error", "unbalanced-braces") in categories
    # scan continued to good file
    assert any(f.file.endswith("Good.java") and f.category == "server_internals" for f in findings)


def test_scan_is_deterministic():
    first = [f.to_dict() for f in scan_project(FIXTURES / "fixture_b_materials")]
    second = [f.to_dict() for f in scan_project(FIXTURES / "fixture_b_materials")]
    assert first == second


def test_scan_ignores_comments_and_strings():
    source = """
    package com.ex;
    import org.bukkit.Material;
    public class X {
        void a() {
            // Material.WOOL in comment should not count
            String s = "Material.INK_SACK in string";
            Material.STONE isFine = Material.STONE;
        }
    }
    """
    findings = scan_java_source(source, "X.java")
    assert findings == []
