"""Phase 7 HITL action handlers with safe offline/in-memory fallbacks."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

APPROVED_LEARNINGS: list[dict[str, Any]] = []


def execute_save_learning(payload: dict[str, Any]) -> dict[str, Any]:
    learning_id = str(payload.get("learning_id") or f"lrn_{uuid4().hex[:12]}")
    record = {
        "learning_id": learning_id,
        "title": str(payload.get("title") or "Untitled learning"),
        "domain": str(payload.get("domain") or "sre"),
        "actionable_rule": str(payload.get("actionable_rule") or ""),
        "source_run_id": str(payload.get("source_run_id") or "unknown"),
        "tenant_id": str(payload.get("tenant_id") or "default"),
        "approved_by": payload.get("approved_by"),
        "saved_at": datetime.now(UTC).isoformat(),
    }
    APPROVED_LEARNINGS.append(record)
    return {
        "mode": "dry_run",
        "saved": True,
        "learning": record,
        "rollback_payload": {
            "reversible": True,
            "compensating_action": "delete_learning",
            "learning_id": learning_id,
            "tenant_id": record["tenant_id"],
        },
    }


def execute_sre_deployment_rollback(payload: dict[str, Any]) -> dict[str, Any]:
    service_name = str(payload.get("service_name") or "unknown-service")
    target_revision = str(payload.get("target_revision") or "previous")
    incident_id = str(payload.get("incident_id") or "")
    return {
        "mode": "dry_run",
        "rolled_back": True,
        "service_name": service_name,
        "target_revision": target_revision,
        "incident_id": incident_id,
        "rollback_payload": {
            "reversible": True,
            "compensating_action": "roll_forward_deployment",
            "service_name": service_name,
            "previous_revision": payload.get("current_revision"),
        },
    }


def execute_security_cve_patch_pr(payload: dict[str, Any]) -> dict[str, Any]:
    cve_id = str(payload.get("cve_id") or "CVE-UNKNOWN")
    package_name = str(payload.get("package_name") or "")
    repo = str(payload.get("repo") or "devworkspace-ops-crew")
    fixed_version = str(payload.get("fixed_version") or "latest")
    return {
        "mode": "dry_run",
        "pr_created": True,
        "repo": repo,
        "cve_id": cve_id,
        "package_name": package_name,
        "fixed_version": fixed_version,
        "rollback_payload": {
            "reversible": True,
            "compensating_action": "close_pr",
            "repo": repo,
            "pr_number": None,
        },
    }


def execute_finops_router_policy_update(payload: dict[str, Any]) -> dict[str, Any]:
    tenant_id = str(payload.get("tenant_id") or "default")
    policy_patch = dict(payload.get("policy_patch") or payload.get("recommended_policy_patch") or {})
    return {
        "mode": "dry_run",
        "policy_updated": True,
        "tenant_id": tenant_id,
        "policy_patch": policy_patch,
        "rollback_payload": {
            "reversible": True,
            "compensating_action": "restore_router_policy",
            "tenant_id": tenant_id,
            "previous_policy": payload.get("previous_policy") or {},
        },
    }


def execute_docs_drift_pr(payload: dict[str, Any]) -> dict[str, Any]:
    repo = str(payload.get("repo") or "devworkspace-ops-crew")
    drifted_files = list(payload.get("drifted_files") or [])
    title = str(payload.get("title") or "docs: sync SPEC and documentation drift")
    return {
        "mode": "dry_run",
        "pr_created": True,
        "repo": repo,
        "title": title,
        "drifted_files": drifted_files,
        "rollback_payload": {
            "reversible": True,
            "compensating_action": "close_pr",
            "repo": repo,
            "pr_number": None,
        },
    }


def execute_release_publish_tag(payload: dict[str, Any]) -> dict[str, Any]:
    repo = str(payload.get("repo") or "devworkspace-ops-crew")
    version = str(payload.get("version") or "v0.0.0")
    release_notes = str(payload.get("release_notes") or "")
    return {
        "mode": "dry_run",
        "tag_published": True,
        "repo": repo,
        "version": version,
        "release_notes_length": len(release_notes),
        "rollback_payload": {
            "reversible": False,
            "compensating_action": None,
            "repo": repo,
            "version": version,
            "reason": "Published release tags require manual remediation",
        },
    }


PHASE7_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "save_learning": execute_save_learning,
    "sre_deployment_rollback": execute_sre_deployment_rollback,
    "security_cve_patch_pr": execute_security_cve_patch_pr,
    "finops_router_policy_update": execute_finops_router_policy_update,
    "docs_drift_pr": execute_docs_drift_pr,
    "release_publish_tag": execute_release_publish_tag,
}
