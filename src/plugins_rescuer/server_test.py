"""Server test stage: run plugin in a headless Paper server inside Docker."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_USER_AGENT = "plugins-rescuer/0.0.1 (https://github.com/plugins-rescuer/plugins-rescuer)"


@dataclass(frozen=True)
class ServerTestResult:
    success: bool
    plugin_enabled: bool
    plugin_exceptions: tuple[str, ...]
    commands_run: tuple[str, ...]
    command_failures: dict[str, str]
    timed_out: bool
    exit_code: int | None
    log_path: str
    duration_seconds: float
    image: str
    command: list[str]
    paper_url: str | None = None
    paper_jar: str | None = None
    error: str | None = None
    levels_reached: tuple[int, ...] = ()
    plugin_command_failures: dict[str, str] | None = None
    environment_command_failures: dict[str, str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "plugin_enabled": self.plugin_enabled,
            "plugin_exceptions": list(self.plugin_exceptions),
            "commands_run": list(self.commands_run),
            "command_failures": dict(self.command_failures),
            "plugin_command_failures": dict(self.plugin_command_failures or {}),
            "environment_command_failures": dict(self.environment_command_failures or {}),
            "timed_out": self.timed_out,
            "exit_code": self.exit_code,
            "log_path": self.log_path,
            "duration_seconds": round(self.duration_seconds, 3),
            "image": self.image,
            "command": list(self.command),
            "paper_url": self.paper_url,
            "paper_jar": self.paper_jar,
            "error": self.error,
            "levels_reached": list(self.levels_reached),
        }


def _http_get_json(url: str, *, user_agent: str = DEFAULT_USER_AGENT, timeout: int = 30) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": user_agent})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        return json.loads(response.read().decode("utf-8"))


def resolve_paper_server_download(
    minecraft_version: str,
    *,
    user_agent: str = DEFAULT_USER_AGENT,
    fetch_json: Callable[[str], Any] | None = None,
) -> dict[str, str]:
    """Resolve a Paper server jar URL via Fill v3 for a specific Minecraft version."""
    fetch = fetch_json or (lambda url: _http_get_json(url, user_agent=user_agent))
    url = f"https://fill.papermc.io/v3/projects/paper/versions/{minecraft_version}/builds"
    data = fetch(url)
    if isinstance(data, dict) and data.get("ok") is False:
        message = data.get("message") or "unknown error"
        raise ValueError(f"Paper downloads API error for {minecraft_version!r}: {message}")
    if not isinstance(data, list):
        raise ValueError(f"Unexpected Paper downloads response for {minecraft_version!r}.")
    for build in data:
        if not isinstance(build, dict):
            continue
        if build.get("channel") != "STABLE":
            continue
        downloads = build.get("downloads")
        if not isinstance(downloads, dict):
            continue
        server = downloads.get("server:default")
        if not isinstance(server, dict):
            continue
        download_url = server.get("url")
        name = server.get("name")
        if isinstance(download_url, str) and download_url:
            return {
                "url": download_url,
                "name": str(name) if name else f"paper-{minecraft_version}.jar",
                "version": minecraft_version,
                "build_id": str(build.get("id", "")),
            }
    raise ValueError(f"No stable Paper server build found for Minecraft {minecraft_version!r}.")


def download_file(
    url: str,
    destination: str | os.PathLike[str],
    *,
    user_agent: str = DEFAULT_USER_AGENT,
    timeout: int = 120,
) -> Path:
    dest = Path(destination)
    dest.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": user_agent})
    with urllib.request.urlopen(request, timeout=timeout) as response, dest.open("wb") as fh:  # noqa: S310
        shutil.copyfileobj(response, fh)
    return dest


def ensure_paper_server_jar(
    minecraft_version: str,
    cache_dir: str | os.PathLike[str],
    *,
    user_agent: str = DEFAULT_USER_AGENT,
    fetch_json: Callable[[str], Any] | None = None,
) -> dict[str, str]:
    resolved = resolve_paper_server_download(
        minecraft_version, user_agent=user_agent, fetch_json=fetch_json
    )
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / resolved["name"]
    if not target.is_file() or target.stat().st_size == 0:
        download_file(resolved["url"], target, user_agent=user_agent)
    resolved["jar_path"] = str(target)
    return resolved


def parse_server_log(log_text: str, *, plugin_name: str, commands: list[str]) -> dict[str, Any]:
    plugin_enabled = False
    plugin_exceptions: list[str] = []
    command_failures: dict[str, str] = {}
    current_command: str | None = None
    pending_plugin_exception: str | None = None
    pending_enable_error = False
    enabled_markers = (
        f"Enabled plugin {plugin_name}",
        f"Enabling {plugin_name}",
        f"Loading server plugin {plugin_name}",
    )

    for raw in log_text.splitlines():
        line = raw.rstrip()
        if any(marker in line for marker in enabled_markers):
            plugin_enabled = True
        if line.startswith("PLUGINS_RESCUER_CMD:"):
            current_command = line.split(":", 1)[1].strip() or None
            continue

        lowered = line.lower()
        is_exception_line = (
            "exception" in lowered
            or line.lstrip().startswith("at ")
            or line.startswith("Caused by:")
        )
        mentions_plugin = plugin_name.lower() in lowered or f"/{plugin_name.lower()}" in lowered
        is_plugin_error = mentions_plugin and (
            "exception" in lowered or "error occurred while" in lowered or "could not" in lowered
        )
        if "error occurred while enabling" in lowered and not mentions_plugin:
            pending_enable_error = True
            pending_plugin_exception = line.strip()
            continue
        if pending_enable_error and mentions_plugin:
            pending_enable_error = False
            is_plugin_error = True

        if is_plugin_error:
            pending_plugin_exception = line.strip()
            is_command_error = "command" in lowered
            enable_related = any(
                token in lowered for token in ("enabling", "loading", "disabling")
            )
            if is_command_error and current_command:
                if current_command not in command_failures:
                    command_failures[current_command] = pending_plugin_exception
            elif current_command and plugin_enabled and not enable_related:
                if current_command not in command_failures:
                    command_failures[current_command] = pending_plugin_exception
            else:
                plugin_exceptions.append(pending_plugin_exception)
                if enable_related or "error occurred while" in lowered or "could not" in lowered:
                    plugin_enabled = False
            continue

        if pending_plugin_exception and is_exception_line:
            detail = line.strip()
            if current_command and current_command in command_failures:
                # command failure detail; don't count as plugin load exception
                pass
            else:
                plugin_exceptions.append(detail)
            continue

        if "Exception" in line and current_command and current_command not in command_failures:
            command_failures[current_command] = line.strip()

        if not is_exception_line and not is_plugin_error and not pending_enable_error:
            pending_plugin_exception = None

    seen: set[str] = set()
    unique_exceptions: list[str] = []
    for item in plugin_exceptions:
        if item in seen:
            continue
        seen.add(item)
        unique_exceptions.append(item)

    return {
        "plugin_enabled": plugin_enabled,
        "plugin_exceptions": unique_exceptions,
        "commands_run": list(commands),
        "command_failures": command_failures,
    }


def server_properties_text() -> str:
    return (
        "online-mode=false\n"
        "level-name=world\n"
        "level-type=FLAT\n"
        "spawn-protection=0\n"
        "spawn-monsters=false\n"
        "max-tick-time=-1\n"
    )


def run_server_test(
    *,
    server_jar: str | os.PathLike[str],
    plugin_jar: str | os.PathLike[str],
    plugin_name: str,
    commands: list[str],
    work_dir: str | os.PathLike[str],
    java_version: int = 25,
    timeout_seconds: int = 120,
    startup_seconds: int = 0,
    command_delay_seconds: float = 1.0,
    image: str | None = None,
    log_name: str = "server-test.log",
) -> ServerTestResult:
    """Run a Paper-like server in Docker and check plugin load/commands."""
    if shutil.which("docker") is None:
        raise RuntimeError("Docker is not available on PATH.")

    server_jar_path = Path(server_jar).resolve()
    plugin_jar_path = Path(plugin_jar).resolve()
    work = Path(work_dir).resolve()
    if not server_jar_path.is_file():
        raise FileNotFoundError(f"Server jar not found: {server_jar_path}")
    if not plugin_jar_path.is_file():
        raise FileNotFoundError(f"Plugin jar not found: {plugin_jar_path}")

    work.mkdir(parents=True, exist_ok=True)
    plugins_dir = work / "plugins"
    plugins_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = work / ".plugins_rescuer_logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / log_name

    server_copy = work / "server.jar"
    shutil.copy2(server_jar_path, server_copy)
    plugin_copy = plugins_dir / plugin_jar_path.name
    shutil.copy2(plugin_jar_path, plugin_copy)
    (work / "eula.txt").write_text("eula=true\n", encoding="utf-8")
    (work / "server.properties").write_text(server_properties_text(), encoding="utf-8")

    image = image or f"eclipse-temurin:{java_version}-jdk"
    container_name = f"plugins-rescuer-server-{os.getpid()}-{int(time.time() * 1000)}"
    docker_cmd = [
        "docker",
        "run",
        "-i",
        "--name",
        container_name,
        "-v",
        f"{str(work)}:/work",
        "-w",
        "/work",
        image,
        "java",
        "-jar",
        "/work/server.jar",
        "nogui",
    ]

    start = time.monotonic()
    timed_out = False
    exit_code: int | None = None
    error: str | None = None
    proc: subprocess.Popen[str] | None = None
    commands_sent = False
    stop_sent = False
    with log_path.open("w", encoding="utf-8", errors="replace") as logf:
        command_line = " ".join(docker_cmd)
        logf.write(
            f"# image: {image}\n# container: {container_name}\n# command: {command_line}\n\n"
        )
        logf.flush()
        try:
            proc = subprocess.Popen(
                docker_cmd,
                stdin=subprocess.PIPE,
                stdout=logf,
                stderr=subprocess.STDOUT,
                text=True,
            )
            while True:
                if proc.poll() is not None:
                    exit_code = proc.returncode
                    break
                log_text = (
                    log_path.read_text(encoding="utf-8", errors="replace")
                    if log_path.exists()
                    else ""
                )
                server_done = 'For help, type "help"' in log_text
                if server_done and not commands_sent:
                    if startup_seconds > 0:
                        time.sleep(startup_seconds)
                    try:
                        assert proc.stdin is not None
                        for cmd in commands:
                            logf.write(f"PLUGINS_RESCUER_CMD:{cmd}\n")
                            logf.flush()
                            proc.stdin.write(cmd + "\n")
                            proc.stdin.flush()
                            time.sleep(command_delay_seconds)
                        commands_sent = True
                        time.sleep(1)
                        proc.stdin.write("stop\n")
                        proc.stdin.flush()
                        stop_sent = True
                    except Exception as exc:  # noqa: BLE001
                        error = f"Failed to send server commands: {exc}"
                        break
                if stop_sent and proc.poll() is None:
                    # give stop a moment to shut down cleanly
                    try:
                        exit_code = proc.wait(timeout=30)
                        break
                    except subprocess.TimeoutExpired:
                        error = error or (
                            "Server did not exit after stop command; forcing container stop."
                        )
                        subprocess.run(
                            ["docker", "stop", "-t", "10", container_name],
                            capture_output=True,
                            text=True,
                            check=False,
                        )
                        try:
                            proc.wait(timeout=15)
                            exit_code = proc.returncode
                        except subprocess.TimeoutExpired:
                            subprocess.run(
                                ["docker", "kill", container_name],
                                capture_output=True,
                                text=True,
                                check=False,
                            )
                            proc.wait(timeout=10)
                            exit_code = proc.returncode
                        break
                if time.monotonic() - start > timeout_seconds:
                    timed_out = True
                    error = f"Server test timed out after {timeout_seconds} seconds."
                    subprocess.run(
                        ["docker", "stop", "-t", "10", container_name],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    try:
                        proc.wait(timeout=15)
                        exit_code = proc.returncode
                    except subprocess.TimeoutExpired:
                        subprocess.run(
                            ["docker", "kill", container_name],
                            capture_output=True,
                            text=True,
                            check=False,
                        )
                        try:
                            proc.wait(timeout=10)
                            exit_code = proc.returncode
                        except Exception:  # noqa: BLE001
                            proc.kill()
                            proc.wait(timeout=10)
                    break
                time.sleep(0.5)
        except Exception as exc:  # noqa: BLE001
            error = error or f"Server test failed to start: {exc}"
            if proc and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)
        finally:
            if proc and proc.stdin:
                try:
                    proc.stdin.close()
                except Exception:  # noqa: BLE001
                    pass
            subprocess.run(
                ["docker", "rm", "-f", container_name],
                capture_output=True,
                text=True,
                check=False,
            )

    duration = time.monotonic() - start
    log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    parsed = parse_server_log(log_text, plugin_name=plugin_name, commands=commands)
    plugin_enabled = bool(parsed["plugin_enabled"])
    plugin_exceptions = tuple(parsed["plugin_exceptions"])
    command_failures = dict(parsed["command_failures"])

    def _is_environment_command_failure(cmd: str) -> bool:
        marker = f"PLUGINS_RESCUER_CMD:{cmd}"
        if marker not in log_text:
            return False
        block = log_text.split(marker, 1)[1]
        # limit to this command block
        for next_cmd in commands:
            next_marker = f"PLUGINS_RESCUER_CMD:{next_cmd}"
            if next_cmd != cmd and next_marker in block:
                block = block.split(next_marker, 1)[0]
        lower_block = block.lower()
        plugin_token = plugin_name.lower()
        has_plugin_frame = (
            plugin_token in lower_block
            or f"in plugin {plugin_token}" in lower_block
            or f"/{plugin_token}" in lower_block
        )
        # Narrow safety net: Paper console command NPE with no plugin frames.
        return (
            "nullpointerexception" in lower_block
            and "commandsource" in lower_block
            and not has_plugin_frame
        )

    environment_command_failures = {
        cmd: msg for cmd, msg in command_failures.items() if _is_environment_command_failure(cmd)
    }
    plugin_command_failures = {
        cmd: msg for cmd, msg in command_failures.items() if cmd not in environment_command_failures
    }

    levels: list[int] = []
    # Level 3: plugin enabled and no plugin load/enable exceptions detected.
    if plugin_enabled and not plugin_exceptions:
        levels.append(3)
        # Level 4: all declared commands ran without plugin-caused exception.
        if commands and not plugin_command_failures and not environment_command_failures and all(
            c in parsed["commands_run"] for c in commands
        ):
            levels.append(4)
        elif not commands:
            pass

    success = 3 in levels and not plugin_command_failures and not timed_out
    if environment_command_failures and 3 in levels:
        # Keep level 3 evidence; command-level proof blocked by server environment.
        error = (
            "Command execution hit server-environment errors with no plugin frames: "
            + ", ".join(sorted(environment_command_failures))
        )
        success = False
    if timed_out and not plugin_enabled:
        success = False
    if error is None and not plugin_enabled and not timed_out:
        error = f"Plugin {plugin_name!r} was not observed as enabled in server log."
    if error is None and plugin_exceptions:
        error = f"Plugin exceptions detected ({len(plugin_exceptions)})."
    if error is None and plugin_command_failures:
        error = f"Plugin command failures detected ({len(plugin_command_failures)})."

    return ServerTestResult(
        success=success,
        plugin_enabled=plugin_enabled,
        plugin_exceptions=plugin_exceptions,
        commands_run=tuple(parsed["commands_run"]),
        command_failures=command_failures,
        plugin_command_failures=plugin_command_failures,
        environment_command_failures=environment_command_failures,
        timed_out=timed_out,
        exit_code=exit_code,
        log_path=str(log_path),
        duration_seconds=duration,
        image=image,
        command=docker_cmd,
        paper_jar=str(server_copy),
        error=error,
        levels_reached=tuple(levels),
    )
