"""AppSec & Governance MCP tools (OSV dependency scan, K8s reachability, SPEC drift) with offline fallback."""

from __future__ import annotations

import re
from copy import deepcopy
from pathlib import Path
from typing import Any

import httpx

from shared.schemas_phase7 import SpecDriftReport

OSV_BATCH_URL = "https://api.osv.dev/v1/querybatch"
_REQ_RE = re.compile(r"^\s*([A-Za-z0-9_.-]+)\s*(?:==|>=|<=|~=|!=|>|<)\s*([A-Za-z0-9_.*+-]+)")
_DEFAULT_MOCK_ADVISORIES: list[dict[str, Any]] = [
    {"cve_id": "CVE-2024-39689", "package_name": "certifi", "installed_version": "2024.2.2", "fixed_version": "2024.7.4", "severity": "MEDIUM", "summary": "Root certificate bundle update advisory."},
]
_mock_security_store: dict[str, Any] = {"advisories": deepcopy(_DEFAULT_MOCK_ADVISORIES), "reachability": {}}


def set_mock_security_data(
    *,
    advisories: list[dict[str, Any]] | None = None,
    reachability: dict[str, dict[str, Any]] | None = None,
) -> None:
    """Override in-memory security advisories or reachability overrides for offline tests."""
    if advisories is not None:
        _mock_security_store["advisories"] = deepcopy(advisories)
    if reachability is not None:
        _mock_security_store["reachability"] = deepcopy(reachability)


def reset_mock_security_store() -> None:
    """Restore default in-memory security mock data."""
    _mock_security_store["advisories"] = deepcopy(_DEFAULT_MOCK_ADVISORIES)
    _mock_security_store["reachability"] = {}


def _parse_requirements(path: Path) -> list[tuple[str, str]]:
    deps: list[tuple[str, str]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        m = _REQ_RE.match(raw.split("#", 1)[0].strip())
        if m:
            deps.append((m.group(1).lower(), m.group(2)))
    return deps


def _scan_result(
    mode: str, source: str, packages_scanned: int, findings: list[dict[str, Any]], partial_failure: bool, errors: list[str]
) -> dict[str, Any]:
    return {
        "mode": mode,
        "source": source,
        "packages_scanned": packages_scanned,
        "findings": findings,
        "partial_failure": partial_failure,
        "scan_status": "incomplete" if partial_failure else "complete",
        "errors": errors,
    }


async def scan_dependencies_osv(
    requirements_path: str = "requirements.txt",
    lockfile_path: str | None = None,
    live: bool = False,
) -> dict[str, Any]:
    """Scan Python dependencies against OSV (or offline mock store); never reports green on failure."""
    target = Path(lockfile_path or requirements_path)
    errors: list[str] = []
    partial_failure = False
    packages: list[tuple[str, str]] = []

    if target.exists() and target.is_file():
        try:
            packages = _parse_requirements(target)
        except Exception as exc:
            partial_failure, errors = True, [f"Failed parsing {target}: {exc}"]
    else:
        partial_failure, errors = True, [f"Dependency file not found: {target}"]

    if not live:
        pkg_names = {name for name, _ in packages}
        advisories = deepcopy(_mock_security_store["advisories"])
        matched = [a for a in advisories if str(a.get("package_name", "")).lower() in pkg_names] if pkg_names else []
        return _scan_result("mock", str(target), len(packages), matched or advisories, partial_failure, errors)

    if not packages:
        return _scan_result("live", str(target), 0, [], True, errors or ["No packages parsed for live OSV scan"])

    queries = [{"package": {"name": name, "ecosystem": "PyPI"}, "version": ver} for name, ver in packages[:100]]
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(OSV_BATCH_URL, json={"queries": queries})
            resp.raise_for_status()
            results = resp.json().get("results") or []
        findings = [
            {"cve_id": v.get("id", "OSV-UNKNOWN"), "package_name": name, "installed_version": ver, "summary": v.get("summary", "")}
            for (name, ver), res in zip(packages[:100], results, strict=False)
            for v in (res.get("vulns") or [])
        ]
        return _scan_result("live", str(target), len(packages), findings, partial_failure, errors)
    except Exception as exc:
        errors.append(f"OSV live query failed: {exc}")
        return _scan_result("mock_fallback", str(target), len(packages), deepcopy(_mock_security_store["advisories"]), True, errors)


async def check_ingress_reachability(
    service_name: str,
    ingress_path: str = "infra/k8s/base/ingress.yaml",
    repo_root: str = ".",
) -> dict[str, Any]:
    """Classify service reachability tier from K8s Ingress and Dockerfiles with concrete evidence."""
    svc = (service_name or "").strip()
    if not svc:
        raise ValueError("service_name cannot be empty")
    override = _mock_security_store["reachability"].get(svc)
    if isinstance(override, dict):
        return {"service_name": svc, "mode": "mock", **deepcopy(override)}

    root = Path(repo_root)
    ing_file = Path(ingress_path) if Path(ingress_path).is_absolute() else root / ingress_path
    if ing_file.exists():
        text = ing_file.read_text(encoding="utf-8")
        if re.search(rf"name:\s*{re.escape(svc)}\b", text):
            has_auth = bool(re.search(r"auth-url|auth-type|oauth|jwt|bearer", text, flags=re.IGNORECASE))
            tier = "internet_auth" if has_auth else "internet_unauth"
            return {"service_name": svc, "reachability_tier": tier, "exposed_in_ingress": True, "evidence": f"Service '{svc}' is exposed in {ing_file.as_posix()} (auth_annotation={has_auth})."}

    dockerfile = root / "services" / svc.replace("-", "_") / "Dockerfile"
    if dockerfile.exists():
        return {"service_name": svc, "reachability_tier": "internal", "exposed_in_ingress": False, "evidence": f"Service '{svc}' has {dockerfile.as_posix()} and is not exposed in {ingress_path}."}
    return {"service_name": svc, "reachability_tier": "unused_image", "exposed_in_ingress": False, "evidence": f"No ingress backend or Dockerfile found for '{svc}' under {root.as_posix()}."}


async def verify_spec_drift(
    repo_root: str = ".",
    spec_path: str = "docs/SPEC.md",
    max_lines: int = 200,
    pr_number: int | None = None,
    target_paths: list[str] | None = None,
) -> dict[str, Any]:
    """Check governed Python modules against the 200-line ceiling and SPEC coverage."""
    root = Path(repo_root)
    files = (
        [Path(p) if Path(p).is_absolute() else root / p for p in target_paths]
        if target_paths is not None
        else [
            *sorted((root / "services" / "mcp_server_service").glob("*.py")),
            *sorted((root / "evals").glob("*.py")),
            root / "services" / "scheduler_service" / "operator_jobs.py",
        ]
    )

    violations: list[dict[str, Any]] = []
    drifted: list[str] = []
    for fpath in files:
        if fpath.exists() and fpath.is_file():
            line_count = len(fpath.read_text(encoding="utf-8", errors="ignore").splitlines())
            if line_count > max_lines:
                rel = fpath.as_posix()
                violations.append({"file": rel, "lines": line_count, "max_lines": max_lines})
                drifted.append(rel)

    spec_file = Path(spec_path) if Path(spec_path).is_absolute() else root / spec_path
    missing_specs = [] if spec_file.exists() else [spec_path]
    passed = not violations and not missing_specs
    summary = (
        f"Spec drift check passed ({len(files)} files checked, max {max_lines} LOC)."
        if passed
        else f"Found {len(violations)} LOC violation(s) and {len(missing_specs)} missing SPEC file(s)."
    )
    report = SpecDriftReport(
        pr_number=pr_number,
        drifted_files=drifted,
        line_limit_violations=violations,
        missing_spec_updates=missing_specs,
        summary=summary,
    )
    return {**report.model_dump(mode="json"), "passed": passed}
