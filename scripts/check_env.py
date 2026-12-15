"""Report Java, Docker, and Git versions."""

from __future__ import annotations

import shutil
import subprocess
import sys


def _run(cmd: list[str]) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=False)
    except Exception as exc:  # noqa: BLE001
        return f"error: {exc}"
    out = (proc.stdout or proc.stderr or "").strip()
    if proc.returncode != 0:
        return f"not available ({out or f'exit {proc.returncode}'})"
    return out.splitlines()[0].strip()


def main() -> int:
    checks = [
        ("Python", [sys.executable, "--version"]),
        ("Java", ["java", "-version"]),
        ("Docker", ["docker", "--version"]),
        ("Docker daemon", ["docker", "info", "--format", "{{.ServerVersion}}"]),
        ("Git", ["git", "--version"]),
    ]
    print("plugins-rescuer environment check")
    for name, cmd in checks:
        exe = cmd[0]
        if exe != sys.executable and shutil.which(exe) is None:
            print(f"{name}: not found on PATH")
            continue
        print(f"{name}: {_run(cmd)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
