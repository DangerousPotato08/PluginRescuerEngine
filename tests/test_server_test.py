"""Unit tests for server test stage (no Docker / no internet)."""

from plugins_rescuer.server_test import (
    parse_server_log,
    resolve_paper_server_download,
    server_properties_text,
)


def test_resolve_paper_server_download_picks_stable_default():
    payload = [
        {
            "id": 500,
            "channel": "EXPERIMENTAL",
            "downloads": {"server:default": {"name": "paper-exp.jar", "url": "https://example/exp.jar"}},
        },
        {
            "id": 499,
            "channel": "STABLE",
            "downloads": {
                "server:default": {
                    "name": "paper-1.20.4-499.jar",
                    "url": "https://fill-data.papermc.io/v1/objects/abc/paper-1.20.4-499.jar",
                }
            },
        },
    ]
    resolved = resolve_paper_server_download("1.20.4", fetch_json=lambda url: payload)
    assert resolved["version"] == "1.20.4"
    assert resolved["build_id"] == "499"
    assert resolved["name"] == "paper-1.20.4-499.jar"
    assert resolved["url"].endswith("paper-1.20.4-499.jar")


def test_resolve_paper_server_download_errors_when_missing():
    try:
        resolve_paper_server_download("9.9.9", fetch_json=lambda url: [])
    except ValueError as exc:
        assert "No stable Paper server build" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_parse_server_log_detects_enabled_and_no_exceptions():
    log = "\n".join(
        [
            "[12:00:00 INFO]: [FixtureAHello] Enabling FixtureAHello v1.0.0",
            "[12:00:00 INFO]: [FixtureAHello] Enabled plugin FixtureAHello v1.0.0",
            "PLUGINS_RESCUER_CMD:hello",
            "[12:00:01 INFO]: Hello from FixtureAHello!",
        ]
    )
    parsed = parse_server_log(log, plugin_name="FixtureAHello", commands=["hello"])
    assert parsed["plugin_enabled"] is True
    assert parsed["plugin_exceptions"] == []
    assert parsed["command_failures"] == {}


def test_parse_server_log_detects_plugin_exception():
    log = "\n".join(
        [
            "[12:00:00 INFO]: [FixtureAHello] Enabling FixtureAHello v1.0.0",
            "[12:00:00 ERROR]: Error occurred while enabling FixtureAHello "
            "v1.0.0 (Is it up to date?)",
            "java.lang.RuntimeException: boom",
            "\tat com.example.hello.HelloPlugin.onEnable(HelloPlugin.java:10)",
        ]
    )
    parsed = parse_server_log(log, plugin_name="FixtureAHello", commands=["hello"])
    assert parsed["plugin_enabled"] is False
    assert any("RuntimeException" in e for e in parsed["plugin_exceptions"])


def test_parse_server_log_detects_command_failure():
    log = "\n".join(
        [
            "[12:00:00 INFO]: Enabled plugin FixtureAHello v1.0.0",
            "PLUGINS_RESCUER_CMD:hello",
            "[12:00:01 ERROR]: Command exception for command 'hello'",
            "java.lang.IllegalStateException: bad",
            "\tat com.example.hello.HelloPlugin.onCommand(HelloPlugin.java:20)",
        ]
    )
    parsed = parse_server_log(log, plugin_name="FixtureAHello", commands=["hello"])
    assert parsed["plugin_enabled"] is True
    assert "hello" in parsed["command_failures"]


def test_server_properties_use_offline_flat_world():
    properties = server_properties_text()
    assert "online-mode=false" in properties
    assert "level-type=FLAT" in properties
    assert "level-name=world" in properties
