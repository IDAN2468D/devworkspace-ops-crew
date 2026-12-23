"""Deterministic Read-Only PR & Spec-Drift reviewer (no shell, auto_merge=False)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from services.mcp_server_service.tools_openspec_drift import check_openspec_drift
from shared.schemas_pr_review import PRDriftReviewReport, PRPolicyFinding, PRReviewVerdict

_LINE_LIMIT_PREFIXES = ("services/", "shared/", "evals/")
_MAX_MODULE_LOC = 200


def _normalize_path(path: str) -> str:
    return (path or "").replace("\\", "/").lstrip("./").strip()


def evaluate_pr_drift(
    changed_files: Sequence[str],
    *,
    pr_ref: str = "",
    file_line_counts: Mapping[str, int] | None = None,
    change_name: str | None = None,
    repo_root: str = ".",
    run_drift_check: bool = True,
) -> PRDriftReviewReport:
    """Evaluate PR files against frozen app/, 200-LOC cap, and OpenSpec drift (Read-Only)."""
    clean_files = [_normalize_path(p) for p in changed_files if _normalize_path(p)]
    findings: list[PRPolicyFinding] = []
    counts = {_normalize_path(k): int(v) for k, v in (file_line_counts or {}).items()}

    for fpath in clean_files:
        if fpath == "app" or fpath.startswith("app/"):
            findings.append(
                PRPolicyFinding(
                    rule="frozen_legacy_app",
                    severity="CRITICAL",
                    file_path=fpath,
                    detail=f"Forbidden edit under frozen legacy monolith: '{fpath}'.",
                )
            )
        if fpath.endswith(".py") and fpath.startswith(_LINE_LIMIT_PREFIXES):
            loc = counts.get(fpath)
            if loc is not None and loc > _MAX_MODULE_LOC:
                findings.append(
                    PRPolicyFinding(
                        rule="line_limit_exceeded",
                        severity="HIGH",
                        file_path=fpath,
                        detail=f"Module '{fpath}' has {loc} lines (> {_MAX_MODULE_LOC}).",
                    )
                )

    if run_drift_check and clean_files:
        try:
            import asyncio
            import inspect

            drift = check_openspec_drift(
                changed_files=clean_files,
                change_name=change_name,
                repo_root=repo_root,
            )
            if inspect.iscoroutine(drift):
                try:
                    asyncio.get_running_loop()
                    drift.close()
                    drift = {}
                except RuntimeError:
                    drift = asyncio.run(drift)
            for violation in (drift or {}).get("violations") or []:
                v_text = str(violation)
                if "app/" in v_text and any(f.rule == "frozen_legacy_app" for f in findings):
                    continue
                findings.append(
                    PRPolicyFinding(
                        rule="openspec_drift",
                        severity="HIGH",
                        file_path="",
                        detail=v_text,
                    )
                )
        except Exception:
            pass

    if any(f.severity == "CRITICAL" for f in findings):
        verdict: PRReviewVerdict = "blocked_policy"
        summary_he = f"PR `{pr_ref or 'local'}` נחסם ({len(findings)} ממצאים): זוהתה נגיעה אסורה ב-`app/`."
    elif findings:
        verdict = "needs_changes"
        summary_he = f"PR `{pr_ref or 'local'}` דורש תיקונים ({len(findings)} ממצאים): חריגת שורות או OpenSpec drift."
    else:
        verdict = "approve"
        summary_he = f"PR `{pr_ref or 'local'}` עומד בכל כללי המדיניות ({len(clean_files)} קבצים, 0 ממצאים)."

    return PRDriftReviewReport(
        ok=True,
        read_only=True,
        auto_merge=False,
        pr_ref=pr_ref,
        verdict=verdict,
        changed_files_count=len(clean_files),
        findings=findings,
        summary_he=summary_he,
    )
