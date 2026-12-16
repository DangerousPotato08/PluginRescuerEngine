import subprocess
from pathlib import Path

from plugins_rescuer.ai_loop import AiSuggestion, run_ai_fix_loop
from plugins_rescuer.build import BuildResult, CompileError


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)


def _init_repo(root: Path) -> None:
    _git(root, "init")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.invalid")


def _commit_all(root: Path, message: str) -> None:
    _git(root, "add", "-A")
    _git(root, "commit", "-m", message)


def _build_result(*, success: bool, errors: list[CompileError], log_path: Path) -> BuildResult:
    return BuildResult(
        success=success,
        exit_code=0 if success else 1,
        jar_path=str(log_path.parent / "plugin.jar") if success else None,
        log_path=str(log_path),
        duration_seconds=0.1,
        timed_out=False,
        image="mock",
        command=["mock"],
        errors=tuple(errors),
    )


def test_ai_loop_applies_good_patch_and_commits(tmp_path: Path):
    root = tmp_path / "repo"
    root.mkdir()
    _init_repo(root)
    src = root / "src"
    src.mkdir()
    target = src / "Main.java"
    target.write_text("public class Main { BROKEN }\n", encoding="utf-8")
    _commit_all(root, "initial")

    diff = """--- a/src/Main.java
+++ b/src/Main.java
@@ -1 +1 @@
-public class Main { BROKEN }
+public class Main { }
"""

    class FakeClient:
        def suggest_patch(self, *, prompt: str) -> AiSuggestion:
            assert "BROKEN" in prompt
            return AiSuggestion(diff=diff, cost_usd=0.01, model="fake", summary="fix compile")

    def build_fn():
        text = target.read_text(encoding="utf-8")
        if "BROKEN" in text:
            return _build_result(
                success=False,
                errors=[CompileError("src/Main.java", 1, 20, "cannot find symbol")],
                log_path=root / "build.log",
            )
        return _build_result(success=True, errors=[], log_path=root / "build.log")

    result = run_ai_fix_loop(
        root,
        errors=[CompileError("src/Main.java", 1, 20, "cannot find symbol")],
        findings=[],
        ai_client=FakeClient(),
        build_fn=build_fn,
    )

    assert result.applied is True
    assert result.stopped_reason == "build_succeeded"
    assert result.total_cost_usd == 0.01
    assert result.files_touched == ["src/Main.java"]
    assert result.attempts[0].accepted is True
    assert result.attempts[0].commit
    assert "BROKEN" not in target.read_text(encoding="utf-8")
    log = subprocess.run(
        ["git", "log", "--oneline"], cwd=root, capture_output=True, text=True, check=True
    )
    assert "ai:" in log.stdout


def test_ai_loop_rejects_patch_touching_other_file(tmp_path: Path):
    root = tmp_path / "repo"
    root.mkdir()
    _init_repo(root)
    (root / "A.java").write_text("class A { BROKEN }\n", encoding="utf-8")
    (root / "B.java").write_text("class B {}\n", encoding="utf-8")
    _commit_all(root, "initial")

    diff = """--- a/B.java
+++ b/B.java
@@ -1 +1 @@
-class B {}
+class B { changed }
"""

    class FakeClient:
        def suggest_patch(self, *, prompt: str) -> AiSuggestion:
            return AiSuggestion(diff=diff, cost_usd=0.02, model="fake")

    def build_fn():
        return _build_result(
            success=False,
            errors=[CompileError("A.java", 1, 1, "bad")],
            log_path=root / "build.log",
        )

    result = run_ai_fix_loop(
        root,
        errors=[CompileError("A.java", 1, 1, "bad")],
        findings=[],
        ai_client=FakeClient(),
        build_fn=build_fn,
        max_attempts_per_file=1,
    )

    assert result.applied is False
    assert result.attempts[0].accepted is False
    assert "disallowed file" in result.attempts[0].reason
    assert (root / "B.java").read_text(encoding="utf-8") == "class B {}\n"
    assert result.total_cost_usd == 0.02


def test_ai_loop_reverts_when_no_improvement(tmp_path: Path):
    root = tmp_path / "repo"
    root.mkdir()
    _init_repo(root)
    target = root / "Main.java"
    target.write_text("class Main { BROKEN }\n", encoding="utf-8")
    _commit_all(root, "initial")

    diff = """--- a/Main.java
+++ b/Main.java
@@ -1 +1 @@
-class Main { BROKEN }
+class Main { STILL_BROKEN }
"""

    class FakeClient:
        def suggest_patch(self, *, prompt: str) -> AiSuggestion:
            return AiSuggestion(diff=diff, cost_usd=0.01, model="fake")

    def build_fn():
        return _build_result(
            success=False,
            errors=[CompileError("Main.java", 1, 1, "bad")],
            log_path=root / "build.log",
        )

    result = run_ai_fix_loop(
        root,
        errors=[CompileError("Main.java", 1, 1, "bad")],
        findings=[],
        ai_client=FakeClient(),
        build_fn=build_fn,
        max_attempts_per_file=2,
    )

    assert result.applied is False
    assert all(not a.accepted for a in result.attempts)
    assert result.attempts[0].reason == "no_improvement"
    assert target.read_text(encoding="utf-8") == "class Main { BROKEN }\n"
    assert result.stopped_reason == "attempts_exhausted"


def test_ai_loop_stops_at_cost_limit(tmp_path: Path):
    root = tmp_path / "repo"
    root.mkdir()
    _init_repo(root)
    target = root / "Main.java"
    target.write_text("class Main { BROKEN }\n", encoding="utf-8")
    _commit_all(root, "initial")

    diff = """--- a/Main.java
+++ b/Main.java
@@ -1 +1 @@
-class Main { BROKEN }
+class Main { STILL_BROKEN }
"""

    class FakeClient:
        def suggest_patch(self, *, prompt: str) -> AiSuggestion:
            return AiSuggestion(diff=diff, cost_usd=0.6, model="fake")

    def build_fn():
        return _build_result(
            success=False,
            errors=[CompileError("Main.java", 1, 1, "bad")],
            log_path=root / "build.log",
        )

    result = run_ai_fix_loop(
        root,
        errors=[CompileError("Main.java", 1, 1, "bad")],
        findings=[],
        ai_client=FakeClient(),
        build_fn=build_fn,
        max_attempts_per_file=3,
        max_total_cost_usd=1.0,
    )

    assert result.applied is False
    assert result.stopped_reason == "cost_limit_reached"
    assert len(result.attempts) == 2
    assert result.attempts[-1].reason == "cost_limit_reached"
    assert result.total_cost_usd == 0.6


def test_ai_loop_no_errors():
    class FakeClient:
        def suggest_patch(self, *, prompt: str) -> AiSuggestion:
            raise AssertionError("should not be called")

    result = run_ai_fix_loop(
        ".",
        errors=[],
        findings=[],
        ai_client=FakeClient(),
        build_fn=lambda: None,  # type: ignore[arg-type]
    )
    assert result.applied is False
    assert result.stopped_reason == "no_errors"
