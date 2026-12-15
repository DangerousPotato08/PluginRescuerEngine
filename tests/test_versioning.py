"""Version parsing and validation tests."""

import pytest

from plugins_rescuer.versioning import (
    MIN_SUPPORTED_SOURCE,
    compare_versions,
    has_paper_api,
    load_version_data,
    parse_version,
    validate_version_pair,
)


def test_parse_legacy_version():
    v = parse_version("1.12.2")
    assert (v.major, v.minor, v.patch) == (1, 12, 2)
    assert str(v) == "1.12.2"


def test_parse_new_scheme_version():
    v = parse_version("26.1.2")
    assert (v.major, v.minor, v.patch) == (26, 1, 2)
    assert str(v) == "26.1.2"


def test_parse_new_scheme_two_segments():
    v = parse_version("26.1")
    assert (v.major, v.minor, v.patch) == (26, 1, 0)
    assert str(v) == "26.1"


def test_version_ordering():
    versions = ["1.12.2", "1.21.11", "26.1", "26.1.2", "26.4"]
    parsed = [parse_version(v) for v in versions]
    assert parsed == sorted(parsed)
    # explicit comparisons
    assert parse_version("1.12.2") < parse_version("1.21.11")
    assert parse_version("1.21.11") < parse_version("26.1")
    assert parse_version("26.1") < parse_version("26.1.2")
    assert parse_version("26.1.2") < parse_version("26.4")


def test_compare_versions():
    assert compare_versions("1.12.2", "26.1.2") == -1
    assert compare_versions("26.1.2", "1.12.2") == 1
    assert compare_versions("26.1.2", "26.1.2") == 0


def test_invalid_version_rejected():
    with pytest.raises(ValueError):
        parse_version("")
    with pytest.raises(ValueError):
        parse_version("1.12.2.3")
    with pytest.raises(ValueError):
        parse_version("abc")
    with pytest.raises(ValueError):
        parse_version("1.12.x")


def test_min_supported_source():
    assert str(MIN_SUPPORTED_SOURCE) == "1.12.2"


def test_reject_source_below_minimum():
    with pytest.raises(ValueError) as exc:
        validate_version_pair("1.8.8", "1.12.2")
    assert "1.12.2" in str(exc.value)
    assert "below minimum" in str(exc.value).lower()


def test_reject_target_not_newer():
    with pytest.raises(ValueError) as exc:
        validate_version_pair("1.12.2", "1.12.2")
    assert "newer" in str(exc.value).lower()
    with pytest.raises(ValueError):
        validate_version_pair("1.16.5", "1.12.2")


def test_reject_target_without_paper_api():
    # 26.1 exists but has no Paper API per data (26.1.1+ does)
    with pytest.raises(ValueError) as exc:
        validate_version_pair("1.12.2", "26.1")
    msg = str(exc.value).lower()
    assert "paper api" in msg


def test_reject_unknown_target():
    with pytest.raises(ValueError) as exc:
        validate_version_pair("1.12.2", "99.1")
    assert "not a known" in str(exc.value).lower()


def test_accept_valid_pair():
    src, tgt = validate_version_pair("1.12.2", "26.1.2")
    assert str(src) == "1.12.2"
    assert str(tgt) == "26.1.2"


def test_version_data_loads():
    data = load_version_data()
    assert data["schema_version"] == 1
    versions = data["versions"]
    assert len(versions) >= 50
    # has required fields
    for entry in versions:
        assert "version" in entry
        assert "order" in entry
        assert "min_java" in entry
        assert "paper_api" in entry
        assert isinstance(entry["min_java"], int)


def test_version_data_contains_key_versions():
    idx = {e["version"]: e for e in load_version_data()["versions"]}
    assert idx["1.12.2"]["min_java"] == 8
    assert idx["1.17"]["min_java"] == 16
    assert idx["1.18"]["min_java"] == 17
    assert idx["1.20.5"]["min_java"] == 21
    assert idx["26.1.2"]["min_java"] == 25
    assert idx["1.12.2"]["paper_api"] is True
    assert idx["26.1.2"]["paper_api"] is True


def test_known_versions_sorted_by_order():
    data = load_version_data()["versions"]
    orders = [e["order"] for e in data]
    assert orders == sorted(orders)
    assert len(set(orders)) == len(orders)


def test_has_paper_api():
    assert has_paper_api("1.12.2") is True
    assert has_paper_api("26.1") is False
