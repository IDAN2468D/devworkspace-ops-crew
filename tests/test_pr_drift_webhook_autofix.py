"""Tests for pr-drift-webhook-autofix (HMAC, SHA dedup, idempotent marker, RBAC, MCP #55)."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from services.api_gateway import main as gateway_main
from services.mcp_server_service.tools_pr_autofix import pr_drift_autofix_suggest
from services.mcp_server_service.tools_registry import TOOL_REGISTRY
from services.notification_service.services.pr_review_commands import handle_pr_command
from services.scheduler_service.pr_drift_autofix import (
    DEFAULT_PR_DEDUP,
    DRIFT_COMMENT_MARKER,
    evaluate_pr_webhook_autofix,
    redact_github_tokens,
)
from shared.events_topics import ALL_TOPICS, TOPIC_PR_DRIFT_WEBHOOK_EVALUATED
from shared.rbac_matrix import _WEBHOOK_RESTRICTED_TOOLS


def _sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def test_registry_and_topic_wired():
    assert "pr_drift_autofix_suggest" in TOOL_REGISTRY
    assert "pr_drift_autofix_suggest" in _WEBHOOK_RESTRICTED_TOOLS
    assert TOPIC_PR_DRIFT_WEBHOOK_EVALUATED in ALL_TOPICS
    assert len(TOOL_REGISTRY) == 64


def test_github_webhook_invalid_hmac_returns_401(monkeypatch: pytest.MonkeyPatch):
    DEFAULT_PR_DEDUP.clear()
    monkeypatch.setattr(gateway_main.settings, "github_webhook_secret", "top-secret-gh")
    raw = json.dumps({"action": "opened", "number": 78}).encode("utf-8")
    with TestClient(gateway_main.app) as client:
        resp = client.post(
            "/api/v1/webhooks/github",
            content=raw,
            headers={"X-GitHub-Event": "pull_request", "X-Hub-Signature-256": "sha256=bad"},
        )
    assert resp.status_code == 401


def test_github_webhook_deduplicates_same_head_sha(monkeypatch: pytest.MonkeyPatch):
    DEFAULT_PR_DEDUP.clear()
    gateway_main.event_bus.published_events.clear()
    secret = "wh-secret-25"
    monkeypatch.setattr(gateway_main.settings, "github_webhook_secret", secret)
    monkeypatch.setattr(gateway_main.settings, "webhook_auto_triage", False)
    payload = {
        "action": "synchronize",
        "number": 78,
        "repository": {"full_name": "acme/devworkspace-ops-crew"},
        "changed_files": ["services/api_gateway/main.py"],
        "pull_request": {
            "number": 78,
            "title": "Drift PR",
            "head": {"sha": "abc1234567890", "ref": "feat/drift"},
            "base": {"ref": "main"},
        },
    }
    raw = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "X-GitHub-Event": "pull_request",
        "X-GitHub-Delivery": "deliv-p25-1",
        "X-Hub-Signature-256": _sign(raw, secret),
    }
    with TestClient(gateway_main.app) as client:
        first = client.post("/api/v1/webhooks/github", content=raw, headers=headers)
        second = client.post("/api/v1/webhooks/github", content=raw, headers=headers)
    assert first.status_code == 200
    assert first.json()["status"] == "accepted"
    assert second.status_code == 200
    assert second.json()["status"] == "duplicate_ignored"
    topics = [t for t, _ in gateway_main.event_bus.published_events]
    assert TOPIC_PR_DRIFT_WEBHOOK_EVALUATED in topics


def test_autofix_suggestion_marker_delta_and_secret_redaction():
    res = evaluate_pr_webhook_autofix(
        pr_number=78,
        changed_files=["app/main.py"],
        repo="acme/repo",
        head_sha="deadbeef1234",
        dry_run=True,
        run_drift_check=False,
    )
    assert res.ok is True
    assert res.has_drift is True
    assert DRIFT_COMMENT_MARKER in res.comment_markdown
    assert "## ADDED Requirements" in res.spec_delta_proposal
    assert res.auto_merge is False
    assert "[REDACTED_GITHUB_TOKEN]" in redact_github_tokens("token=ghp_1234567890abcdef")


def test_mcp_tool_55_rbac_and_hitl_gate():
    denied = pr_drift_autofix_suggest(pr_number=78, post_comment=True, caller_role="viewer")
    assert denied["ok"] is False
    assert denied["status_code"] == 403
    assert denied["error"] == "forbidden"

    dev_denied_post = pr_drift_autofix_suggest(pr_number=78, post_comment=True, caller_role="developer")
    assert dev_denied_post["status_code"] == 403

    hitl_needed = pr_drift_autofix_suggest(
        pr_number=78, changed_files=["app/legacy.py"], dry_run=False, post_comment=True, hitl_approved=False, caller_role="admin",
    )
    assert hitl_needed["status"] == "hitl_required"
    assert hitl_needed["hitl_required"] is True

    dry_ok = pr_drift_autofix_suggest(
        pr_number=78, changed_files=["app/legacy.py"], dry_run=True, caller_role="developer",
    )
    assert dry_ok["ok"] is True
    assert dry_ok["has_drift"] is True
    assert DRIFT_COMMENT_MARKER in dry_ok["comment_markdown"]


@pytest.mark.asyncio
async def test_telegram_pr_autofix_command():
    sent: list[str] = []

    async def _send(_cid: str, txt: str, **_kw):
        sent.append(txt)

    res = await handle_pr_command("123", "autofix 78 app/main.py", send_fn=_send)
    assert res["ok"] is True
    assert res["type"] == "pr_autofix"
    assert res["suggestion"]["has_drift"] is True
    assert any("HITL" in s for s in sent)
