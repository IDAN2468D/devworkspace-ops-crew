"""Isolated Sandbox runner for CI Self-Healer (E2B / Docker / deterministic Mock)."""

from __future__ import annotations

import asyncio
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

try:
    from shared.schemas_phase10 import SandboxRunResult
except ImportError:

    class SandboxRunResult(BaseModel):  # type: ignore[no-redef]
        run_id: str
        backend: Literal["e2b", "docker", "mock"]
        repo: str
        pr_number: int | None = None
        tests_passed: bool
        lint_passed: bool
        patch_diff: str
        logs_excerpt: str = Field(max_length=4000)
        duration_ms: int


SandboxBackend = Literal["e2b", "docker", "mock"]
MAX_LOGS_EXCERPT = 4000
_TRUNCATION_SUFFIX = "\n...[truncated]"


def truncate_logs(text: str, limit: int = MAX_LOGS_EXCERPT) -> str:
    """Truncate sandbox logs to strictly <= limit characters."""
    if len(text) <= limit:
        return text
    if limit <= len(_TRUNCATION_SUFFIX):
        return text[:limit]
    return text[: limit - len(_TRUNCATION_SUFFIX)] + _TRUNCATION_SUFFIX


def build_pr_verification_comment(result: SandboxRunResult) -> str:
    """Format a SandboxRunResult as a PR proof summary for HITL review."""
    t_badge = "PASS" if result.tests_passed else "FAIL"
    l_badge = "PASS" if result.lint_passed else "FAIL"
    return (
        f"### Sandbox Verification (`{result.backend}` | `{result.run_id}`)\n"
        f"- **Repo:** `{result.repo}` | **Duration:** `{result.duration_ms}ms`\n"
        f"- **Tests (`pytest`):** `{t_badge}` | **Lint (`ruff`):** `{l_badge}`\n\n"
        f"```text\n{truncate_logs(result.logs_excerpt, 1500)}\n```"
    )


class SandboxRunner:
    """Applies a patch diff inside an isolated sandbox and runs pytest + ruff."""

    def __init__(
        self,
        *,
        backend: str | None = None,
        e2b_api_key: str | None = None,
        docker_image: str = "python:3.11-slim",
        timeout_seconds: int = 120,
    ) -> None:
        raw = (backend or os.getenv("SANDBOX_BACKEND", "mock")).strip().lower()
        self.backend: SandboxBackend = raw if raw in ("e2b", "docker", "mock") else "mock"  # type: ignore[assignment]
        self.e2b_api_key = e2b_api_key if e2b_api_key is not None else os.getenv("E2B_API_KEY", "")
        self.docker_image = docker_image
        self.timeout_seconds = timeout_seconds

    async def run_patch_verification(
        self,
        *,
        repo: str,
        patch_diff: str,
        pr_number: int | None = None,
        test_command: str = "pytest -q",
        lint_command: str = "ruff check .",
        workdir: str | None = None,
        mock_tests_passed: bool | None = None,
        mock_lint_passed: bool | None = None,
        mock_logs: str | None = None,
    ) -> SandboxRunResult:
        started = time.perf_counter()
        if self.backend == "docker":
            tests_ok, lint_ok, logs = await self._run_docker(patch_diff, test_command, lint_command, workdir)
        elif self.backend == "e2b":
            tests_ok, lint_ok, logs = await self._run_e2b(patch_diff, test_command, lint_command)
        else:
            tests_ok, lint_ok, logs = self._run_mock(
                repo, patch_diff, mock_tests_passed=mock_tests_passed, mock_lint_passed=mock_lint_passed, mock_logs=mock_logs
            )
        return SandboxRunResult(
            run_id=f"sbx_{uuid4().hex[:10]}",
            backend=self.backend,
            repo=repo,
            pr_number=pr_number,
            tests_passed=tests_ok,
            lint_passed=lint_ok,
            patch_diff=patch_diff,
            logs_excerpt=truncate_logs(logs, MAX_LOGS_EXCERPT),
            duration_ms=max(1, int((time.perf_counter() - started) * 1000)),
        )

    def _run_mock(
        self,
        repo: str,
        patch_diff: str,
        *,
        mock_tests_passed: bool | None = None,
        mock_lint_passed: bool | None = None,
        mock_logs: str | None = None,
    ) -> tuple[bool, bool, str]:
        s = patch_diff.strip()
        tests_ok = (bool(s) and "FAIL_TEST" not in s and "SyntaxError" not in s) if mock_tests_passed is None else mock_tests_passed
        lint_ok = (bool(s) and "LINT_ERROR" not in s and "unused_import" not in s) if mock_lint_passed is None else mock_lint_passed
        if mock_logs is not None:
            return tests_ok, lint_ok, mock_logs
        logs = (
            f"[mock-sandbox] repo={repo}\n"
            f"[ruff] {'All checks passed!' if lint_ok else 'E401/F401 lint violation detected'}\n"
            f"[pytest] {'12 passed in 0.42s' if tests_ok else '1 failed, 11 passed in 0.51s'}"
        )
        return tests_ok, lint_ok, logs

    async def _run_docker(
        self, patch_diff: str, test_command: str, lint_command: str, workdir: str | None
    ) -> tuple[bool, bool, str]:
        with tempfile.TemporaryDirectory(prefix="ci_sandbox_") as tmp:
            (Path(tmp) / "fix.patch").write_text(patch_diff, encoding="utf-8")
            script = (
                f"git apply /patch/fix.patch || true; {lint_command}; LINT_RC=$?; "
                f"{test_command}; TEST_RC=$?; echo SANDBOX_RC:$LINT_RC:$TEST_RC"
            )
            cmd = [
                "docker", "run", "--rm", "--network=none", "--memory=512m", "--cpus=1",
                "-v", f"{workdir or tmp}:/workspace", "-v", f"{tmp}:/patch:ro",
                "-w", "/workspace", self.docker_image, "sh", "-c", script,
            ]
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
                )
                stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=self.timeout_seconds)
                output = stdout.decode("utf-8", errors="replace")
            except (FileNotFoundError, TimeoutError, OSError) as exc:
                return False, False, f"[docker-sandbox] execution error: {exc}"
            lint_ok, tests_ok = self._parse_rc_marker(output)
            return tests_ok, lint_ok, output

    async def _run_e2b(
        self, patch_diff: str, test_command: str, lint_command: str
    ) -> tuple[bool, bool, str]:
        if not self.e2b_api_key:
            return False, False, "[e2b-sandbox] E2B_API_KEY is not configured"
        try:
            from e2b_code_interpreter import Sandbox  # type: ignore[import-not-found]
        except ImportError:
            return False, False, "[e2b-sandbox] e2b_code_interpreter package not installed"

        def _exec() -> tuple[bool, bool, str]:
            with Sandbox(api_key=self.e2b_api_key) as sbx:
                sbx.files.write("/tmp/fix.patch", patch_diff)
                res: Any = sbx.commands.run(
                    f"git apply /tmp/fix.patch || true; {lint_command}; LINT_RC=$?; "
                    f"{test_command}; TEST_RC=$?; echo SANDBOX_RC:$LINT_RC:$TEST_RC"
                )
                out = f"{getattr(res, 'stdout', '')}\n{getattr(res, 'stderr', '')}"
                lint_ok, tests_ok = self._parse_rc_marker(out)
                return tests_ok, lint_ok, out

        try:
            return await asyncio.wait_for(asyncio.to_thread(_exec), timeout=self.timeout_seconds)
        except Exception as exc:
            return False, False, f"[e2b-sandbox] execution error: {exc}"

    @staticmethod
    def _parse_rc_marker(output: str) -> tuple[bool, bool]:
        for line in reversed(output.splitlines()):
            if line.startswith("SANDBOX_RC:") and len(parts := line.split(":")) == 3:
                return parts[1].strip() == "0", parts[2].strip() == "0"
        return False, False
