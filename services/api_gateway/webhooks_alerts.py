"""Prometheus Alertmanager webhook handler and secret verification."""

from __future__ import annotations

import hmac
import json
import logging
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request, status

from services.api_gateway.webhooks_github import (
    UNTRUSTED_WEBHOOK_RULE,
    verify_github_signature,
    wrap_untrusted_data,
)
from services.api_gateway.webhooks_proxy import proxy_webhook_if_enabled
from shared.events import TOPIC_SRE_INCIDENT_DIAGNOSED, KafkaEventBus
from shared.schemas_phase7 import AlertmanagerWebhookPayload

logger = logging.getLogger(__name__)


def verify_alertmanager_secret(
    body: bytes,
    signature_header: str | None,
    token_header: str | None,
    auth_header: str | None,
    secret: str,
) -> bool:
    """Verify Alertmanager webhook via HMAC-SHA256 signature, X-Webhook-Token, or Bearer token."""
    if not secret:
        return True
    if signature_header and signature_header.startswith("sha256="):
        return verify_github_signature(body, signature_header, secret)
    if token_header:
        return hmac.compare_digest(token_header, secret)
    if auth_header and auth_header.lower().startswith("bearer "):
        return hmac.compare_digest(auth_header[7:].strip(), secret)
    return False


def register_alertmanager_webhook(router: APIRouter, settings: Any, event_bus: KafkaEventBus) -> None:
    @router.post("/alertmanager")
    async def alertmanager_webhook(request: Request) -> Any:
        proxied = await proxy_webhook_if_enabled(request, settings, "alertmanager")
        if proxied is not None:
            return proxied
        body = await request.body()
        am_secret = str(getattr(settings, "alertmanager_webhook_secret", "") or "")
        if am_secret and not verify_alertmanager_secret(
            body=body,
            signature_header=request.headers.get("x-alertmanager-signature") or request.headers.get("x-hub-signature-256"),
            token_header=request.headers.get("x-webhook-token"),
            auth_header=request.headers.get("authorization"),
            secret=am_secret,
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing Alertmanager webhook signature or secret token.",
            )

        try:
            raw: dict[str, Any] = json.loads(body.decode("utf-8")) if body else {}
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid JSON payload: {exc}") from exc
        if not isinstance(raw, dict):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Alertmanager webhook payload must be a JSON object.",
            )

        normalized = {
            "status": raw.get("status", "firing"),
            "receiver": raw.get("receiver", "ops-crew"),
            "alerts": raw.get("alerts") or [],
            "common_labels": raw.get("common_labels") or raw.get("commonLabels") or {},
            "common_annotations": raw.get("common_annotations") or raw.get("commonAnnotations") or {},
        }
        try:
            parsed = AlertmanagerWebhookPayload.model_validate(normalized)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid Alertmanager payload schema: {exc}"
            ) from exc

        services_set: set[str] = set()
        severities: list[str] = []
        alert_names: list[str] = []
        for alert in parsed.alerts:
            labels = alert.get("labels") if isinstance(alert, dict) else {}
            if isinstance(labels, dict):
                svc = labels.get("service") or labels.get("job")
                if svc:
                    services_set.add(str(svc))
                if labels.get("severity"):
                    severities.append(str(labels["severity"]).upper())
                if labels.get("alertname"):
                    alert_names.append(str(labels["alertname"]))
        if not services_set:
            fallback_svc = parsed.common_labels.get("service") or parsed.common_labels.get("job")
            if fallback_svc:
                services_set.add(fallback_svc)

        top_severity = next((s for s in ("CRITICAL", "HIGH", "MEDIUM", "LOW") if s in severities), "MEDIUM")
        services_list = sorted(services_set)
        untrusted_alerts = wrap_untrusted_data(json.dumps(parsed.model_dump(mode="json"), ensure_ascii=False), source="alertmanager")
        triage_prompt = (
            f"{UNTRUSTED_WEBHOOK_RULE}\n"
            f"Prometheus Alertmanager alert ({parsed.status}) for services {services_list or ['unknown']} "
            f"(severity={top_severity}, alerts={alert_names}). Investigate root cause with IncidentSREAgent:\n"
            f"{untrusted_alerts}"
        )

        domain_event = await event_bus.publish(
            topic=TOPIC_SRE_INCIDENT_DIAGNOSED,
            event_type="webhook.alertmanager.received",
            payload={
                "alert_status": parsed.status, "receiver": parsed.receiver,
                "alerts_received": len(parsed.alerts), "services": services_list,
                "alert_names": alert_names, "severity": top_severity,
                "trigger_source": "alertmanager", "alerts": parsed.alerts,
            },
            key=services_list[0] if services_list else parsed.receiver,
        )

        auto_triage_triggered, auto_triage_error = False, None
        if settings.webhook_auto_triage and parsed.status.lower() == "firing":
            ops_url = f"{settings.ops_agent_service_url.rstrip('/')}/api/v1/ops/run"
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.post(
                        ops_url,
                        json={
                            "prompt": triage_prompt,
                            "session_id": f"webhook-alertmanager-{domain_event.event_id}",
                            "trigger_source": "alertmanager",
                        },
                        headers={"X-Trigger-Source": "alertmanager"},
                    )
                    if resp.is_success:
                        auto_triage_triggered = True
                    else:
                        auto_triage_error = f"HTTP {resp.status_code}"
            except Exception as exc:
                auto_triage_error = str(exc)
                logger.warning("Alertmanager auto-triage ops-agent-service unreachable: %s", exc)

        response: dict[str, Any] = {
            "status": "accepted", "alert_status": parsed.status, "receiver": parsed.receiver,
            "alerts_received": len(parsed.alerts), "services": services_list, "severity": top_severity,
            "event_id": domain_event.event_id, "auto_triage_triggered": auto_triage_triggered,
        }
        if auto_triage_error is not None:
            response["auto_triage_error"] = auto_triage_error
        return response
