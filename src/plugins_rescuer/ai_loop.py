"""Stage 7 AI fix loop (mockable, no network)."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from plugins_rescuer.build import BuildResult, CompileError


class AiClient(Protocol):
    def suggest_patch(self, *, prompt: str) -> AiSuggestion:
        ...


@dataclass(frozen=True)
class AiSuggestion:
    diff: str
    cost_usd: float = 0.0
    model: str = "mock"
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "diff": self.diff,
            "cost_usd": self.cost_usd,
            "model": self.model,
            "summary": self.summary,
        }


@dataclass
class PatchAttempt:
    file: str
    attempt: int
    accepted: bool
    reason: str
    cost_usd: float
    model: str
    summary: str
    error_count_before: int
    error_count_after: int | None
    diff: str
    commit: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "attempt": self.attempt,
            "accepted": self.accepted,
            "reason": self.reason,
            "cost_usd": self.cost_usd,
            "model": self.model,
            "summary": self.summary,
            "error_count_before": self.error_count_before,
            "error_count_after": self.error_count_after,
            "diff": self.diff,
            "commit": self.commit,
        }


@dataclass
class AiLoopResult:
    applied: bool
    attempts: list[PatchAttempt] = field(default_factory=list)
    total_cost_usd: float = 0.0
    files_touched: list[str] = field(default_factory=list)
    stopped_reason: str = "not_run"
    final_errors: list[dict[str, Any]] = field(default_factory=list)
    log_path: str | None = None
    final_build: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "applied": self.applied,
            "attempts": [item.to_dict() for item in self.attempts],
            "total_cost_usd": round(self.total_cost_usd, 6),
            "files_touched": list(self.files_touched),
            "stopped_reason": self.stopped_reason,
            "final_errors": list(self.final_errors),
            "log_path": self.log_path,
            "final_build": self.final_build,
        }


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def _touched_files(diff: str) -> list[str]:
    files: list[str] = []
    for line in diff.splitlines():
        if line.startswith(("+++ ", "--- ")):
            path = line[4:].strip()
            if path == "/dev/null":
                continue
            if path.startswith("a/") or path.startswith("b/"):
                path = path[2:]
            path = path.replace("\\", "/")
            if path and path not in files:
                files.append(path)
    return files


def _normalize_diff(diff: str) -> str:
    text = diff.replace("\r\n", "\n")
    if not text.endswith("\n"):
        text += "\n"
    return text


def validate_patch(diff: str, allowed_file: str) -> str | None:
    if not diff or not diff.strip():
        return "empty diff"
    touched = _touched_files(diff)
    if not touched:
        return "diff does not name any file"
    normalized_allowed = allowed_file.replace("\\", "/")
    for path in touched:
        if path != normalized_allowed:
            return f"diff touches disallowed file {path!r}"
    if not any(line.startswith("@@") for line in diff.splitlines()):
        return "diff has no hunks"
    return None


def apply_patch(root: Path, diff: str, allowed_file: str) -> tuple[bool, str]:
    reason = validate_patch(diff, allowed_file)
    if reason:
        return False, reason
    normalized = _normalize_diff(diff)
    check = subprocess.run(
        ["git", "apply", "--check", "--whitespace=nowarn", "-"],
        cwd=root,
        input=normalized,
        capture_output=True,
        text=True,
        check=False,
    )
    if check.returncode != 0:
        msg = (check.stderr or check.stdout).strip() or "git apply --check failed"
        return False, msg
    apply = subprocess.run(
        ["git", "apply", "--whitespace=nowarn", "-"],
        cwd=root,
        input=normalized,
        capture_output=True,
        text=True,
        check=False,
    )
    if apply.returncode != 0:
        msg = (apply.stderr or apply.stdout).strip() or "git apply failed"
        return False, msg
    return True, "applied"


def revert_file(root: Path, allowed_file: str) -> None:
    subprocess.run(
        ["git", "restore", "--source=HEAD", "--staged", "--worktree", "--", allowed_file],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def commit_ai_patch(root: Path, allowed_file: str, summary: str) -> str:
    add = _git(root, "add", "-A", "--", allowed_file)
    if add.returncode != 0:
        raise RuntimeError(f"git add failed: {(add.stderr or add.stdout).strip()}")
    message = f"ai: fix {allowed_file}"
    if summary:
        safe = " ".join(summary.split())
        message = f"ai: {safe}"[:72]
    commit = subprocess.run(
        [
            "git",
            "-c",
            "user.name=Plugins Rescuer AI",
            "-c",
            "user.email=plugins-rescuer-ai@example.invalid",
            "commit",
            "-m",
            message,
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if commit.returncode != 0:
        raise RuntimeError(f"git commit failed: {(commit.stderr or commit.stdout).strip()}")
    head = _git(root, "rev-parse", "HEAD")
    if head.returncode != 0:
        raise RuntimeError(f"git rev-parse failed: {(head.stderr or head.stdout).strip()}")
    return head.stdout.strip()


def _errors_for_file(errors: list[CompileError], file_path: str) -> list[CompileError]:
    normalized = file_path.replace("\\", "/")
    return [item for item in errors if item.file.replace("\\", "/") == normalized]


def _build_prompt(
    file_path: str,
    source: str,
    errors: list[CompileError],
    findings: list[dict[str, Any]],
) -> str:
    lines = [
        "Fix the compile errors in this file. Return a unified diff only.",
        "",
        f"File: {file_path}",
        "",
        "Errors:",
    ]
    for err in errors:
        lines.append(f"- line {err.line}, col {err.column}: {err.message}")
    relevant = [f for f in findings if f.get("file") == file_path]
    notes: list[str] = []
    for finding in relevant:
        for note in finding.get("api_differences", []) or []:
            summary = note.get("summary")
            replacement = note.get("replacement")
            if summary and replacement:
                notes.append(f"- {summary} Replacement: {replacement}")
    if notes:
        lines.extend(["", "API notes:", *notes])
    lines.extend(["", "Source:", source])
    return "\n".join(lines)


def _append_attempt(log_path: Path, attempt: PatchAttempt) -> None:
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(attempt.to_dict(), ensure_ascii=False) + "\n")


def run_ai_fix_loop(
    project_dir: str | Path,
    *,
    errors: list[CompileError],
    findings: list[dict[str, Any]],
    ai_client: AiClient,
    build_fn: Callable[[], BuildResult],
    max_attempts_per_file: int = 3,
    max_total_cost_usd: float = 1.0,
) -> AiLoopResult:
    root = Path(project_dir).resolve()
    result = AiLoopResult(applied=False, final_errors=[e.to_dict() for e in errors])
    if not errors:
        result.stopped_reason = "no_errors"
        return result

    logs_dir = root / ".plugins_rescuer_logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "ai-patches.jsonl"
    result.log_path = str(log_path)

    current_errors = list(errors)
    files: list[str] = []
    for err in current_errors:
        if err.file not in files:
            files.append(err.file)

    for file_path in files:
        file_attempts = 0
        while file_attempts < max_attempts_per_file:
            file_errors = _errors_for_file(current_errors, file_path)
            if not file_errors:
                break
            if result.total_cost_usd >= max_total_cost_usd:
                result.stopped_reason = "cost_limit_reached"
                return result

            source_path = root / file_path
            if not source_path.exists():
                result.stopped_reason = "missing_file"
                return result
            source = source_path.read_text(encoding="utf-8", errors="replace")
            prompt = _build_prompt(file_path, source, file_errors, findings)

            file_attempts += 1
            before_count = len(current_errors)
            try:
                suggestion = ai_client.suggest_patch(prompt=prompt)
            except Exception as exc:  # noqa: BLE001
                attempt = PatchAttempt(
                    file=file_path,
                    attempt=file_attempts,
                    accepted=False,
                    reason=f"client_error:{exc}",
                    cost_usd=0.0,
                    model="unknown",
                    summary="",
                    error_count_before=before_count,
                    error_count_after=before_count,
                    diff="",
                )
                result.attempts.append(attempt)
                _append_attempt(log_path, attempt)
                result.stopped_reason = "client_error"
                return result

            cost = float(suggestion.cost_usd)
            model = suggestion.model
            summary = suggestion.summary
            diff = suggestion.diff

            if result.total_cost_usd + cost > max_total_cost_usd:
                attempt = PatchAttempt(
                    file=file_path,
                    attempt=file_attempts,
                    accepted=False,
                    reason="cost_limit_reached",
                    cost_usd=cost,
                    model=model,
                    summary=summary,
                    error_count_before=before_count,
                    error_count_after=before_count,
                    diff=diff,
                )
                result.attempts.append(attempt)
                _append_attempt(log_path, attempt)
                result.stopped_reason = "cost_limit_reached"
                return result

            result.total_cost_usd += cost
            ok, reason = apply_patch(root, diff, file_path)
            if not ok:
                attempt = PatchAttempt(
                    file=file_path,
                    attempt=file_attempts,
                    accepted=False,
                    reason=reason,
                    cost_usd=cost,
                    model=model,
                    summary=summary,
                    error_count_before=before_count,
                    error_count_after=before_count,
                    diff=diff,
                )
                result.attempts.append(attempt)
                _append_attempt(log_path, attempt)
                continue

            build = build_fn()
            after_errors = list(build.errors)
            after_count = len(after_errors)
            if build.success or after_count < before_count:
                commit = commit_ai_patch(root, file_path, summary)
                attempt = PatchAttempt(
                    file=file_path,
                    attempt=file_attempts,
                    accepted=True,
                    reason="build_succeeded" if build.success else "error_count_decreased",
                    cost_usd=cost,
                    model=model,
                    summary=summary,
                    error_count_before=before_count,
                    error_count_after=after_count,
                    diff=diff,
                    commit=commit,
                )
                result.applied = True
                if file_path not in result.files_touched:
                    result.files_touched.append(file_path)
                result.attempts.append(attempt)
                _append_attempt(log_path, attempt)
                current_errors = after_errors
                result.final_errors = [e.to_dict() for e in current_errors]
                result.final_build = build.to_dict()
                if build.success:
                    result.stopped_reason = "build_succeeded"
                    return result
                continue

            revert_file(root, file_path)
            attempt = PatchAttempt(
                file=file_path,
                attempt=file_attempts,
                accepted=False,
                reason="no_improvement",
                cost_usd=cost,
                model=model,
                summary=summary,
                error_count_before=before_count,
                error_count_after=after_count,
                diff=diff,
            )
            result.attempts.append(attempt)
            _append_attempt(log_path, attempt)
            result.final_errors = [e.to_dict() for e in current_errors]
            result.final_build = build.to_dict()

    result.final_errors = [e.to_dict() for e in current_errors]
    if not current_errors:
        result.stopped_reason = "build_succeeded"
    elif result.stopped_reason == "not_run":
        result.stopped_reason = "attempts_exhausted"
    return result
