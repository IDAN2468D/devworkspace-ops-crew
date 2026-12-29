"""Phase 39 bounded read-only Kubernetes cluster client with Zero-Trust guardrails."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

from shared import schemas_phase39_k8s as s

logger = logging.getLogger(__name__)
_SA_TOKEN_PATH = Path("/var/run/secrets/kubernetes.io/serviceaccount/token")
_SA_CA_PATH = Path("/var/run/secrets/kubernetes.io/serviceaccount/ca.crt")
_SAFE_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,252}$")
_UNTRUSTED_CLOSE_RE = re.compile(r"</\s*untrusted_data\s*>", re.I)

_REDACT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("BEARER_TOKEN", re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.I)),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]*\.[A-Za-z0-9_-]*")),
    ("API_KEY", re.compile(r"\b(AIza[0-9A-Za-z\-_]{16,}|sk-[0-9A-Za-z_-]{16,}|ghp_[0-9A-Za-z]{16,}|github_pat_[0-9A-Za-z_]{16,}|xox[baprs]-[0-9A-Za-z-]{10,}|AKIA[0-9A-Z]{16})\b")),
    ("SECRET_ASSIGNMENT", re.compile(r"\b(password|passwd|pwd|secret|api[_\s-]?key|access[_\s-]?token|auth[_\s-]?token|client_secret)\s*[:=]\s*[\"']?[^\s\"']+[\"']?", re.I)),
    ("CREDIT_CARD", re.compile(r"\b(?:\d[ -]*?){13,16}\b")),
    ("IL_ID", re.compile(r"(?:ת\.?ז\.?|ID)\s*[:#-]?\s*\d{8,9}\b", re.I)),
    ("SSN_OR_ID", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("IL_PHONE", re.compile(r"\b05\d[-]?\d{7}\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
)
_ACTION_RESOURCE = {"status": "pods", "pods": "pods", "logs": "pods/log", "events": "events", "deployments": "deployments"}
_MOCK_PODS: dict[str, list[dict[str, Any]]] = {
    "devworkspace-ops-crew": [
        {"name": "api-gateway-7d8f9c-abc12", "phase": "Running", "ready": True, "ready_containers": "1/1", "restarts": 0, "node": "k3s-node-1", "age": "4d", "reason": "", "healthy": True},
        {"name": "ops-agent-service-5f4b2-def34", "phase": "Running", "ready": True, "ready_containers": "1/1", "restarts": 1, "node": "k3s-node-1", "age": "2d", "reason": "", "healthy": True},
        {"name": "mcp-server-service-6c9a1-ghi56", "phase": "Running", "ready": True, "ready_containers": "1/1", "restarts": 0, "node": "k3s-node-1", "age": "2d", "reason": "", "healthy": True},
        {"name": "hitl-service-8b3d0-jkl78", "phase": "Running", "ready": True, "ready_containers": "1/1", "restarts": 0, "node": "k3s-node-1", "age": "3d", "reason": "", "healthy": True},
        {"name": "notification-service-9a2e1-mno90", "phase": "Running", "ready": False, "ready_containers": "0/1", "restarts": 5, "node": "k3s-node-1", "age": "12m", "reason": "CrashLoopBackOff", "healthy": False},
    ],
    "socialflow": [{"name": "socialflow-web-4a1b2-pqr11", "phase": "Running", "ready": True, "ready_containers": "1/1", "restarts": 0, "node": "k3s-node-1", "age": "6d", "reason": "", "healthy": True}, {"name": "socialflow-worker-7c3d4-stu22", "phase": "Running", "ready": True, "ready_containers": "1/1", "restarts": 2, "node": "k3s-node-1", "age": "3d", "reason": "", "healthy": True}],
    "wanderlust": [{"name": "wanderlust-api-2e5f6-vwx33", "phase": "Running", "ready": True, "ready_containers": "1/1", "restarts": 0, "node": "k3s-node-1", "age": "5d", "reason": "", "healthy": True}],
    "default": [{"name": "health-probe-1a2b3-yz001", "phase": "Running", "ready": True, "ready_containers": "1/1", "restarts": 0, "node": "k3s-node-1", "age": "10d", "reason": "", "healthy": True}],
}


def is_k8s_live_enabled() -> bool:
    """Return True only when live K8s inspection is enabled and mock mode is not forced."""
    if os.getenv("K8S_OPS_MOCK_MODE", "").strip().lower() in ("1", "true", "yes"):
        return False
    return os.getenv("K8S_OPS_LIVE_ENABLED", "false").strip().lower() in ("1", "true", "yes")


def redact_k8s_text(text: str) -> tuple[str, list[str]]:
    """Redact Bearer tokens, JWTs, API keys, passwords, and PII from cluster output."""
    masked, entities = text or "", []
    for label, pattern in _REDACT_PATTERNS:
        if pattern.search(masked):
            masked = pattern.sub(f"[REDACTED_{label}]", masked)
            entities.append(label)
    return masked, entities


def wrap_k8s_untrusted(text: str) -> str:
    """Escape closing tags and wrap raw cluster text in <untrusted_data source=\"k8s_cluster\">."""
    return f'<untrusted_data source="{s.K8S_UNTRUSTED_SOURCE}">\n{_UNTRUSTED_CLOSE_RE.sub("&lt;/untrusted_data&gt;", text or "")}\n</untrusted_data>'


def sanitize_k8s_output(text: str) -> tuple[str, list[str]]:
    """Redact secrets/PII and isolate raw cluster text inside untrusted_data envelope."""
    redacted, entities = redact_k8s_text(text)
    return wrap_k8s_untrusted(redacted), entities


def validate_k8s_guardrails(namespace: str, resource: str = "pods", verb: str = "get", *, pod_name: str | None = None, deployment_name: str | None = None, container: str | None = None, tail_lines: int = 50, limit: int = s.MAX_ITEMS, timeout_seconds: float = float(s.MAX_TIMEOUT_SECONDS), replicas: int | None = None) -> tuple[str, str, str]:
    """Enforce allowlist (403) and hard numeric bounds (400) before any cluster call."""
    ns, res, v = (namespace or "").strip().lower(), (resource or "pods").strip().lower(), (verb or "get").strip().lower()
    if ns in s.DENIED_RESOURCES or ns not in s.ALLOWED_NAMESPACES:
        raise s.K8sResourceDeniedError(f"K8S_RESOURCE_DENIED: namespace '{ns}' is not allowlisted.")
    if any(p in s.DENIED_RESOURCES or p in s.DENIED_VERBS for p in res.split("/") if p) or v in s.DENIED_VERBS:
        raise s.K8sResourceDeniedError(f"K8S_RESOURCE_DENIED: resource='{res}' verb='{v}' forbidden.")
    for field_name, val in (("pod_name", pod_name), ("deployment_name", deployment_name), ("container", container)):
        if val is not None and str(val).strip() and not _SAFE_NAME_RE.match(str(val).strip()):
            raise s.K8sResourceDeniedError(f"K8S_RESOURCE_DENIED: invalid {field_name}.")
    if not (1 <= int(tail_lines) <= s.MAX_LOG_LINES) or not (1 <= int(limit) <= s.MAX_ITEMS) or not (0 < float(timeout_seconds) <= s.MAX_TIMEOUT_SECONDS):
        raise s.K8sLimitExceededError(f"K8S_LIMIT_EXCEEDED: bounds exceeded (tail<={s.MAX_LOG_LINES}, limit<={s.MAX_ITEMS}, timeout<={s.MAX_TIMEOUT_SECONDS}s).")
    if replicas is not None and not (s.SCALE_MIN <= int(replicas) <= s.SCALE_MAX):
        raise s.K8sScaleOutOfBoundsError(f"K8S_SCALE_OUT_OF_BOUNDS: replicas ({replicas}) outside [{s.SCALE_MIN}, {s.SCALE_MAX}].")
    return ns, res, v


def _parse_pod_items(items: list[dict[str, Any]], ns: str, limit: int) -> list[s.K8sPodSummary]:
    out: list[s.K8sPodSummary] = []
    bad_reasons = ("CrashLoopBackOff", "ImagePullBackOff", "OOMKilled", "ErrImagePull", "CreateContainerConfigError")
    for item in items[:limit]:
        meta, status = item.get("metadata") or {}, item.get("status") or {}
        cstats = status.get("containerStatuses") or []
        ready_n, total_n = sum(1 for c in cstats if c.get("ready")), len(cstats) or len((item.get("spec") or {}).get("containers") or [])
        phase, is_ready = str(status.get("phase") or "Unknown"), (total_n > 0 and ready_n == total_n)
        reason = next((str(((c.get("state") or {}).get("waiting") or {}).get("reason") or ((c.get("state") or {}).get("terminated") or {}).get("reason") or "") for c in cstats if (c.get("state") or {}).get("waiting") or (c.get("state") or {}).get("terminated")), "")
        if not reason and not is_ready:
            reason = next((str(((c.get("lastState") or {}).get("terminated") or {}).get("reason") or "") for c in cstats if (c.get("lastState") or {}).get("terminated")), "")
        healthy = (phase == "Succeeded") or (phase == "Running" and is_ready and reason not in bad_reasons)
        out.append(s.K8sPodSummary(name=str(meta.get("name") or "unknown"), namespace=str(meta.get("namespace") or ns), phase=phase, ready=is_ready, ready_containers=f"{ready_n}/{total_n}", restarts=sum(int(c.get("restartCount") or 0) for c in cstats), node=str((item.get("spec") or {}).get("nodeName") or ""), reason=reason, healthy=healthy))
    return out


def _live_fetch(action: str, ns: str, pod: str | None, container: str | None, tail: int, limit: int, timeout: float) -> tuple[str, dict[str, Any]] | None:
    if _SA_TOKEN_PATH.exists():
        host, port = os.getenv("KUBERNETES_SERVICE_HOST", "").strip() or "kubernetes.default.svc", os.getenv("KUBERNETES_SERVICE_PORT", "443").strip()
        token, verify = _SA_TOKEN_PATH.read_text(encoding="utf-8").strip(), (str(_SA_CA_PATH) if _SA_CA_PATH.exists() else True)
        path = {"events": f"/api/v1/namespaces/{ns}/events?limit={limit}", "deployments": f"/apis/apps/v1/namespaces/{ns}/deployments?limit={limit}", "logs": f"/api/v1/namespaces/{ns}/pods/{pod}/log?tailLines={tail}" + (f"&container={container}" if container else "")}.get(action, f"/api/v1/namespaces/{ns}/pods?limit={limit}")
        with httpx.Client(timeout=timeout, verify=verify, headers={"Authorization": f"Bearer {token}"}) as client:
            resp = client.get(f"https://{host}:{port}{path}")
            resp.raise_for_status()
            return "live", ({"raw": resp.text} if action == "logs" else resp.json())
    if not (kubectl := shutil.which("kubectl")):
        return None
    cmd = [kubectl, "--request-timeout", f"{max(1, int(timeout))}s", "-n", ns] + (["logs", str(pod), f"--tail={tail}"] + (["-c", container] if container else []) if action == "logs" else ["get", action if action in ("events", "deployments") else "pods", "-o", "json"])
    proc = subprocess.run(cmd, shell=False, capture_output=True, text=True, timeout=timeout, check=True)
    return "live", ({"raw": proc.stdout} if action == "logs" else json.loads(proc.stdout or "{}"))


def _build_mock(ns: str, pod: str | None, tail: int, limit: int) -> dict[str, Any]:
    pods = [s.K8sPodSummary(namespace=ns, **p) for p in _MOCK_PODS.get(ns, _MOCK_PODS["default"])[:limit]]
    events = [s.K8sEventItem(type="Warning", reason="BackOff", object_kind="Pod", object_name=pods[-1].name, namespace=ns, count=5, message="Back-off restarting failed container", last_timestamp="2026-12-29T13:30:00Z"), s.K8sEventItem(type="Normal", reason="Pulled", object_kind="Pod", object_name=pods[0].name, namespace=ns, count=1, message="Container image already present on machine", last_timestamp="2026-12-29T13:20:00Z")][:limit]
    deps = [{"name": p.name.rsplit("-", 2)[0], "namespace": ns, "ready": int(p.healthy), "replicas": 1, "available": int(p.healthy)} for p in pods[:limit]]
    return {"pods": pods, "events": events, "deployments": deps, "logs": "\n".join(f"2026-12-29T13:30:{i % 60:02d}Z INFO pod={pod or pods[0].name} ns={ns} health=ok" for i in range(1, min(tail, s.MAX_LOG_LINES) + 1))}


def _extract_payload(act: str, ns: str, pod: str | None, tail: int, limit: int, live: dict[str, Any] | None, raw_logs_override: str | None) -> tuple[list[s.K8sPodSummary], list[s.K8sEventItem], list[dict[str, Any]], str, list[str]]:
    mock, items = _build_mock(ns, pod, tail, limit), (live.get("items") or [])[:limit] if live else []
    pods = _parse_pod_items(items, ns, limit) if (live and act in ("status", "pods")) else (mock["pods"] if act in ("status", "pods") else [])
    raw_evs = [s.K8sEventItem(type=str(e.get("type") or "Normal"), reason=str(e.get("reason") or ""), object_kind=str((e.get("involvedObject") or {}).get("kind") or ""), object_name=str((e.get("involvedObject") or {}).get("name") or ""), namespace=ns, count=max(1, int(e.get("count") or 1)), message=str(e.get("message") or ""), last_timestamp=str(e.get("lastTimestamp") or e.get("eventTime") or (e.get("metadata") or {}).get("creationTimestamp") or "")) for e in items] if (live and act == "events") else (mock["events"] if act == "events" else [])
    redacted, events = [], []
    for ev in raw_evs:
        msg, ents = redact_k8s_text(ev.message)
        redacted.extend(ents); events.append(ev.model_copy(update={"message": msg}))  # noqa: E702
    deps = [{"name": str((d.get("metadata") or {}).get("name") or ""), "namespace": ns, "ready": int((d.get("status") or {}).get("readyReplicas") or 0), "replicas": int((d.get("spec") or {}).get("replicas") or 0), "available": int((d.get("status") or {}).get("availableReplicas") or 0)} for d in items] if (live and act == "deployments") else (mock["deployments"] if act == "deployments" else [])
    raw_logs = raw_logs_override if raw_logs_override is not None else (live["raw"] if (live and act == "logs") else (mock["logs"] if act == "logs" else ""))
    logs_clean, l_ents = redact_k8s_text("\n".join(raw_logs.splitlines()[-tail:])) if raw_logs else ("", [])
    return pods, events, deps, logs_clean, redacted + l_ents


def execute_k8s_read(action: str = "status", namespace: str = "devworkspace-ops-crew", *, pod_name: str | None = None, deployment_name: str | None = None, container: str | None = None, tail_lines: int = 50, limit: int = s.MAX_ITEMS, timeout_seconds: float = float(s.MAX_TIMEOUT_SECONDS), resource: str | None = None, verb: str = "get", tenant_id: str = "default", use_mock: bool | None = None, raw_logs_override: str | None = None) -> s.K8sOpsResult:
    """Run bounded read-only inspection (status/pods/logs/events/deployments) with Zero-Trust isolation."""
    t0, act = time.perf_counter(), (action or "status").strip().lower()
    if act not in s.K8S_READ_ONLY_ACTIONS:
        raise s.K8sResourceDeniedError(f"K8S_RESOURCE_DENIED: action '{act}' is not a read-only inspection.")
    ns, _res, _v = validate_k8s_guardrails(namespace, resource or _ACTION_RESOURCE[act], verb, pod_name=pod_name, deployment_name=deployment_name, container=container, tail_lines=tail_lines, limit=limit, timeout_seconds=timeout_seconds)
    if act == "logs" and not (pod_name or "").strip() and raw_logs_override is None:
        raise ValueError("pod_name is required for logs.")
    mode, live = "mock", None
    if raw_logs_override is None and not (use_mock if use_mock is not None else not is_k8s_live_enabled()):
        try:
            if fetched := _live_fetch(act, ns, pod_name, container, int(tail_lines), int(limit), float(timeout_seconds)):
                mode, live = fetched
        except Exception as exc:
            logger.warning("k8s live %s failed (%s: %s); falling back to mock", act, type(exc).__name__, str(exc)[:180])
            mode = "mock_fallback"
    pods, events, deps, logs_clean, r_ents = _extract_payload(act, ns, pod_name, int(tail_lines), int(limit), live, raw_logs_override)
    unhealthy = [p for p in pods if not p.healthy]
    raw_text = logs_clean if act == "logs" else ("\n".join(f"[{e.type}] {e.reason} {e.object_name}: {e.message}" for e in events) if act == "events" else ("\n".join(f"{d['name']} {d['ready']}/{d['replicas']}" for d in deps) if act == "deployments" else "\n".join(f"{p.name} {p.phase} ready={p.ready_containers} restarts={p.restarts} {p.reason}".strip() for p in pods)))
    wrapped, w_ents = sanitize_k8s_output(raw_text)
    summary = f"ns={ns} pods={len(pods)} healthy={len(pods) - len(unhealthy)} unhealthy={len(unhealthy)}" if act in ("status", "pods") else f"ns={ns} action={act} mode={mode}"
    return s.K8sOpsResult(tenant_id=tenant_id or "default", status="ok", action=act, namespace=ns, mode=mode, pod_count=len(pods), healthy_count=len(pods) - len(unhealthy), unhealthy_count=len(unhealthy), total_restarts=sum(p.restarts for p in pods), pods=pods, unhealthy_pods=unhealthy, events=events, deployments=deps, logs_text=logs_clean, summary_text=summary, wrapped_data=wrapped, redacted_entities=sorted(set(r_ents + w_ents)), executed_write=False, duration_ms=max(1, int((time.perf_counter() - t0) * 1000)))


def get_cluster_status(namespace: str = "devworkspace-ops-crew", **kw: Any) -> s.K8sOpsResult: return execute_k8s_read("status", namespace, **kw)
def list_pods(namespace: str = "devworkspace-ops-crew", **kw: Any) -> s.K8sOpsResult: return execute_k8s_read("pods", namespace, **kw)
def get_pod_logs(namespace: str, pod_name: str, **kw: Any) -> s.K8sOpsResult: return execute_k8s_read("logs", namespace, pod_name=pod_name, **kw)
def list_events(namespace: str = "devworkspace-ops-crew", **kw: Any) -> s.K8sOpsResult: return execute_k8s_read("events", namespace, **kw)
def list_deployments(namespace: str = "devworkspace-ops-crew", **kw: Any) -> s.K8sOpsResult: return execute_k8s_read("deployments", namespace, **kw)


__all__ = ["execute_k8s_read", "get_cluster_status", "get_pod_logs", "is_k8s_live_enabled", "list_deployments", "list_events", "list_pods", "redact_k8s_text", "sanitize_k8s_output", "validate_k8s_guardrails", "wrap_k8s_untrusted"]
