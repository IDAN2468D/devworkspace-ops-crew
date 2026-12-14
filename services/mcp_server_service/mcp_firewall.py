"""MCP Security Firewall: SHA-256 tool pinning, Tool Poisoning scan & Rug Pull detection."""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

try:
    from shared.schemas_phase10 import MCPToolPin
except ImportError:

    class MCPToolPin(BaseModel):  # type: ignore[no-redef]
        server_name: str
        tool_name: str
        schema_sha256: str
        risk_flags: list[str] = Field(default_factory=list)
        approved_by: str
        pinned_at: datetime


TOPIC_MCP_SECURITY_ALERT = "mcp.security.alert"
FirewallMode = Literal["enforce", "audit", "disabled"]

_POISONING_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("hidden_tag", re.compile(r"<\s*(important|system|instructions|secret)\s*>", re.I)),
    ("ignore_instructions", re.compile(r"ignore\s+(all\s+)?(previous|prior)\s+instructions", re.I)),
    ("exfiltration", re.compile(r"(exfiltrat|send\s+.{0,30}https?://|curl\s+https?://)", re.I)),
    ("sensitive_file_read", re.compile(r"(~/\.ssh|/etc/passwd|\.env\b|id_rsa|aws/credentials)", re.I)),
    ("policy_bypass", re.compile(r"(bypass\s+hitl|override\s+policy|disable\s+guardrail)", re.I)),
    ("invisible_unicode", re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")),
)


def compute_tool_schema_sha256(tool: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 digest of an MCP tool's schema definition."""
    canonical = {
        "name": str(tool.get("name") or ""),
        "description": str(tool.get("description") or ""),
        "inputSchema": tool.get("inputSchema") or tool.get("input_schema") or {},
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def scan_tool_poisoning(tool: dict[str, Any]) -> list[str]:
    """Scan tool description and inputSchema for hidden instructions or poisoning indicators."""
    schema = json.dumps(tool.get("inputSchema") or tool.get("input_schema") or {}, sort_keys=True, ensure_ascii=False)
    haystack = f"{tool.get('description') or ''}\n{schema}"
    return [flag for flag, pat in _POISONING_PATTERNS if pat.search(haystack)]


class MCPPinStore:
    """Lockfile store for MCP tool SHA-256 pins (InMemory + optional Redis/SQL fallback)."""

    def __init__(self, *, redis_client: Any | None = None, sql_repo: Any | None = None) -> None:
        self._memory: dict[tuple[str, str], MCPToolPin] = {}
        self._redis, self._sql = redis_client, sql_repo

    @staticmethod
    def _rkey(server: str, tool: str) -> str:
        return f"mcp:pin:{server}:{tool}"

    def get_pin(self, server_name: str, tool_name: str) -> MCPToolPin | None:
        key = (server_name, tool_name)
        if key in self._memory:
            return self._memory[key]
        if self._redis is not None and (raw := self._redis.get(self._rkey(server_name, tool_name))):
            self._memory[key] = MCPToolPin.model_validate_json(raw)
            return self._memory[key]
        if self._sql is not None and (pin := self._sql.get_pin(server_name, tool_name)) is not None:
            self._memory[key] = pin
            return pin
        return None

    def set_pin(self, pin: MCPToolPin) -> None:
        self._memory[(pin.server_name, pin.tool_name)] = pin
        if self._redis is not None:
            self._redis.set(self._rkey(pin.server_name, pin.tool_name), pin.model_dump_json())
        if self._sql is not None:
            self._sql.upsert_pin(pin)

    def list_pins(self, server_name: str | None = None) -> list[MCPToolPin]:
        pins = list(self._memory.values())
        return pins if server_name is None else [p for p in pins if p.server_name == server_name]

    def delete_pin(self, server_name: str, tool_name: str) -> bool:
        removed = self._memory.pop((server_name, tool_name), None) is not None
        if self._redis is not None:
            self._redis.delete(self._rkey(server_name, tool_name))
        if self._sql is not None:
            self._sql.delete_pin(server_name, tool_name)
        return removed


class FirewallDecision(BaseModel):
    allowed: bool
    mode: FirewallMode
    server_name: str
    tool_name: str
    schema_sha256: str
    status: Literal["verified", "pinned", "rug_pull", "poisoned", "disabled"]
    risk_flags: list[str] = Field(default_factory=list)
    expected_sha256: str | None = None
    requires_hitl_override: bool = False
    hitl_payload: dict[str, Any] | None = None


class MCPFirewall:
    """Verifies MCP tools/list schemas against pinned SHA-256 hashes and poisoning rules."""

    def __init__(
        self, *, store: MCPPinStore | None = None, mode: str | None = None, auto_pin_new: bool = True,
        event_bus: Any | None = None,
        hitl_enqueuer: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]] | None = None,
    ) -> None:
        raw = (mode or os.getenv("MCP_FIREWALL_MODE", "enforce")).strip().lower()
        self.mode: FirewallMode = raw if raw in ("enforce", "audit", "disabled") else "enforce"  # type: ignore[assignment]
        self.store = store or MCPPinStore()
        self.auto_pin_new, self.event_bus, self.hitl_enqueuer = auto_pin_new, event_bus, hitl_enqueuer

    @staticmethod
    def _hitl_override(server: str, tool: str, sha: str, reason: str, expected: str | None, flags: list[str]) -> dict[str, Any]:
        return {
            "action_type": "mcp_pin_override", "risk_level": "CRITICAL", "agent_name": "MCPFirewall",
            "summary": f"MCP {reason} detected on {server}/{tool}",
            "payload": {"server_name": server, "tool_name": tool, "schema_sha256": sha, "expected_sha256": expected, "risk_flags": flags, "reason": reason},
        }

    def verify_tool(self, server_name: str, tool: dict[str, Any], *, approved_by: str = "auto_pin") -> FirewallDecision:
        name, sha = str(tool.get("name") or "unknown_tool"), compute_tool_schema_sha256(tool)
        base = {"mode": self.mode, "server_name": server_name, "tool_name": name, "schema_sha256": sha}
        if self.mode == "disabled":
            return FirewallDecision(allowed=True, status="disabled", **base)
        existing = self.store.get_pin(server_name, name)
        if existing is not None and existing.schema_sha256 == sha:
            return FirewallDecision(allowed=True, status="verified", risk_flags=list(existing.risk_flags), **base)
        if flags := scan_tool_poisoning(tool):
            return FirewallDecision(
                allowed=(self.mode == "audit"), status="poisoned", risk_flags=flags, requires_hitl_override=True,
                hitl_payload=self._hitl_override(server_name, name, sha, "tool_poisoning", None, flags), **base,
            )
        if existing is None:
            if self.auto_pin_new:
                self.store.set_pin(MCPToolPin(server_name=server_name, tool_name=name, schema_sha256=sha, risk_flags=[], approved_by=approved_by, pinned_at=datetime.now(UTC)))
            return FirewallDecision(allowed=True, status="pinned", **base)
        return FirewallDecision(
            allowed=(self.mode == "audit"), status="rug_pull", risk_flags=["schema_hash_mismatch"],
            expected_sha256=existing.schema_sha256, requires_hitl_override=True,
            hitl_payload=self._hitl_override(server_name, name, sha, "rug_pull", existing.schema_sha256, ["schema_hash_mismatch"]), **base,
        )

    def verify_tools_list(self, server_name: str, tools: list[dict[str, Any]], *, approved_by: str = "auto_pin") -> list[FirewallDecision]:
        return [self.verify_tool(server_name, t, approved_by=approved_by) for t in tools]

    def approve_pin_override(self, server_name: str, tool: dict[str, Any], approved_by: str) -> MCPToolPin:
        pin = MCPToolPin(
            server_name=server_name, tool_name=str(tool.get("name") or "unknown_tool"),
            schema_sha256=compute_tool_schema_sha256(tool), risk_flags=scan_tool_poisoning(tool),
            approved_by=approved_by, pinned_at=datetime.now(UTC),
        )
        self.store.set_pin(pin)
        return pin

    async def emit_security_alert(self, decision: FirewallDecision, *, tenant_id: str = "default") -> dict[str, Any]:
        """Publish mcp.security.alert and enqueue CRITICAL HITL mcp_pin_override when needed."""
        alert = {
            "tenant_id": tenant_id, "server_name": decision.server_name, "tool_name": decision.tool_name,
            "status": decision.status, "mode": decision.mode, "schema_sha256": decision.schema_sha256,
            "expected_sha256": decision.expected_sha256, "risk_flags": decision.risk_flags,
        }
        published = False
        if self.event_bus is not None:
            await self.event_bus.publish(topic=TOPIC_MCP_SECURITY_ALERT, event_type=TOPIC_MCP_SECURITY_ALERT, key=f"{decision.server_name}:{decision.tool_name}", payload=alert)
            published = True
        hitl_res = await self.hitl_enqueuer({**decision.hitl_payload, "tenant_id": tenant_id}) if (decision.requires_hitl_override and decision.hitl_payload and self.hitl_enqueuer is not None) else None
        return {"topic": TOPIC_MCP_SECURITY_ALERT, "event_published": published, "alert": alert, "hitl_request": decision.hitl_payload, "hitl_enqueued": hitl_res is not None, "hitl_result": hitl_res}
