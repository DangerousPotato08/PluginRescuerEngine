"""Docker integration tests for server test stage (offline fake server)."""

from __future__ import annotations

import subprocess
import zipfile
from pathlib import Path

import pytest

from plugins_rescuer.build import docker_available
from plugins_rescuer.server_test import run_server_test

pytestmark = pytest.mark.skipif(not docker_available(), reason="Docker daemon not available")

FAKE_SERVER_JAVA = r"""
import java.io.*;
import java.util.*;
import java.util.jar.*;

public class FakeServer {
    public static void main(String[] args) throws Exception {
        System.out.println("[12:00:00 INFO]: Starting fake Paper server");
        File pluginsDir = new File("plugins");
        File[] jars = pluginsDir.listFiles((d, n) -> n.endsWith(".jar"));
        List<String> enabled = new ArrayList<String>();
        if (jars != null) {
            Arrays.sort(jars);
            for (File jar : jars) {
                String name = readPluginName(jar);
                if (name == null) continue;
                System.out.println("[12:00:00 INFO]: [" + name + "] Enabling " + name + " v1.0.0");
                if (new File("fake-fail-onenable-" + name).exists()) {
                    System.out.println(
                        "[12:00:00 ERROR]: Error occurred while enabling " + name
                        + " v1.0.0 (Is it up to date?)");
                    System.out.println("java.lang.RuntimeException: Simulated enable failure");
                    System.out.println("\tat com.example.Fake.onEnable(Fake.java:1)");
                    continue;
                }
                System.out.println("[12:00:00 INFO]: Enabled plugin " + name + " v1.0.0");
                enabled.add(name);
            }
        }
        System.out.println("[12:00:00 INFO]: Done! For help, type \"help\"");
        BufferedReader br = new BufferedReader(new InputStreamReader(System.in));
        String line;
        while ((line = br.readLine()) != null) {
            line = line.trim();
            if (line.isEmpty()) continue;
            if (line.equalsIgnoreCase("stop")) {
                System.out.println("[12:00:00 INFO]: Stopping server");
                break;
            }
            boolean handled = false;
            for (String name : enabled) {
                if (new File("fake-fail-command-" + line).exists()) {
                    System.out.println(
                        "[12:00:00 ERROR]: Command exception for command '" + line
                        + "' in plugin " + name);
                    System.out.println("java.lang.IllegalStateException: Simulated failure");
                    System.out.println("\tat com.example.Fake.onCommand(Fake.java:2)");
                    handled = true;
                    break;
                }
            }
            if (!handled) {
                System.out.println("[12:00:00 INFO]: Command executed: " + line);
            }
        }
    }

    static String readPluginName(File jar) throws Exception {
        JarFile jf = new JarFile(jar);
        try {
            JarEntry entry = jf.getJarEntry("plugin.yml");
            if (entry == null) return null;
            InputStream is = jf.getInputStream(entry);
            BufferedReader br = new BufferedReader(new InputStreamReader(is, "UTF-8"));
            String line;
            while ((line = br.readLine()) != null) {
                line = line.trim();
                if (line.startsWith("name:")) {
                    return line.substring(5).trim();
                }
            }
            return null;
        } finally {
            jf.close();
        }
    }
}
"""

HANGING_SERVER_JAVA = r"""
public class HangingServer {
    public static void main(String[] args) throws Exception {
        System.out.println("[12:00:00 INFO]: Starting hanging fake server");
        while (true) { Thread.sleep(1000); }
    }
}
"""


def _build_fake_server_jar(tmp_path: Path, *, source: str, main_class: str) -> Path:
    src_dir = tmp_path / f"src_{main_class}"
    src_dir.mkdir()
    java_file = src_dir / f"{main_class}.java"
    java_file.write_text(source, encoding="utf-8")
    cmd = [
        "docker", "run", "--rm",
        "-v", f"{src_dir}:/work",
        "-w", "/work",
        "eclipse-temurin:25-jdk",
        "sh", "-c",
        f"javac {main_class}.java && "
        f"jar --create --file server.jar --main-class {main_class} {main_class}.class",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
    assert r.returncode == 0, r.stdout + r.stderr
    jar = src_dir / "server.jar"
    assert jar.is_file()
    return jar


def _make_plugin_jar(path: Path, *, name: str, commands: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    commands_block = ""
    if commands:
        commands_block = "commands:\n" + "".join(
            f"  {cmd}:\n    description: {cmd}\n    usage: /{cmd}\n" for cmd in commands
        )
    plugin_yml = f"name: {name}\nversion: 1.0.0\nmain: com.example.{name}\n{commands_block}"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("plugin.yml", plugin_yml)
    return path


def test_known_good_plugin_reaches_level_3_and_4(tmp_path: Path):
    server_jar = _build_fake_server_jar(tmp_path, source=FAKE_SERVER_JAVA, main_class="FakeServer")
    plugin_jar = _make_plugin_jar(tmp_path / "plugin.jar", name="FixtureAHello", commands=["hello"])
    result = run_server_test(
        server_jar=server_jar, plugin_jar=plugin_jar, plugin_name="FixtureAHello",
        commands=["hello"], work_dir=tmp_path / "run", java_version=25,
        timeout_seconds=60, startup_seconds=0,
    )
    assert result.success is True
    assert result.plugin_enabled is True
    assert result.plugin_exceptions == ()
    assert result.command_failures == {}
    assert 3 in result.levels_reached
    assert 4 in result.levels_reached


def test_plugin_enable_exception_detected(tmp_path: Path):
    server_jar = _build_fake_server_jar(tmp_path, source=FAKE_SERVER_JAVA, main_class="FakeServer")
    plugin_jar = _make_plugin_jar(tmp_path / "plugin.jar", name="BrokenPlugin", commands=["hello"])
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "fake-fail-onenable-BrokenPlugin").write_text("x", encoding="utf-8")
    result = run_server_test(
        server_jar=server_jar, plugin_jar=plugin_jar, plugin_name="BrokenPlugin",
        commands=["hello"], work_dir=run_dir, java_version=25,
        timeout_seconds=60, startup_seconds=0,
    )
    assert result.success is False
    assert result.plugin_enabled is False
    assert result.plugin_exceptions
    assert 3 not in result.levels_reached
    assert 4 not in result.levels_reached


def test_command_failure_detected(tmp_path: Path):
    server_jar = _build_fake_server_jar(tmp_path, source=FAKE_SERVER_JAVA, main_class="FakeServer")
    plugin_jar = _make_plugin_jar(tmp_path / "plugin.jar", name="CmdPlugin", commands=["hello"])
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "fake-fail-command-hello").write_text("x", encoding="utf-8")
    result = run_server_test(
        server_jar=server_jar, plugin_jar=plugin_jar, plugin_name="CmdPlugin",
        commands=["hello"], work_dir=run_dir, java_version=25,
        timeout_seconds=60, startup_seconds=0,
    )
    assert result.plugin_enabled is True
    assert result.command_failures
    assert "hello" in result.command_failures
    assert 3 in result.levels_reached
    assert 4 not in result.levels_reached


def test_timeout_kills_server_and_no_container_left(tmp_path: Path):
    server_jar = _build_fake_server_jar(
        tmp_path, source=HANGING_SERVER_JAVA, main_class="HangingServer"
    )
    plugin_jar = _make_plugin_jar(tmp_path / "plugin.jar", name="HangPlugin", commands=[])
    result = run_server_test(
        server_jar=server_jar, plugin_jar=plugin_jar, plugin_name="HangPlugin",
        commands=[], work_dir=tmp_path / "run", java_version=25,
        timeout_seconds=5, startup_seconds=0,
    )
    assert result.timed_out is True
    assert result.success is False
    container_name = result.command[3]
    ps = subprocess.run(
        ["docker", "ps", "-a", "--filter", f"name={container_name}", "--format", "{{.Names}}"],
        capture_output=True, text=True, check=False,
    )
    assert container_name not in ps.stdout
