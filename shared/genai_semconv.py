"""OpenTelemetry GenAI Semantic Conventions v0.1.0 constants, builders, and span helpers."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

GENAI_SEMCONV_VERSION = "0.1.0"

# Standard OpenTelemetry GenAI Semantic Conventions v0.1.0 attribute keys
GEN_AI_OPERATION_NAME = "gen_ai.operation.name"
GEN_AI_SYSTEM = "gen_ai.system"
GEN_AI_REQUEST_MODEL = "gen_ai.request.model"
GEN_AI_RESPONSE_MODEL = "gen_ai.response.model"
GEN_AI_AGENT_NAME = "gen_ai.agent.name"
GEN_AI_AGENT_ID = "gen_ai.agent.id"
GEN_AI_TOOL_NAME = "gen_ai.tool.name"
GEN_AI_TOOL_CALL_ID = "gen_ai.tool.call.id"
GEN_AI_USAGE_INPUT_TOKENS = "gen_ai.usage.input_tokens"
GEN_AI_USAGE_OUTPUT_TOKENS = "gen_ai.usage.output_tokens"
GEN_AI_CONVERSATION_ID = "gen_ai.conversation.id"
GEN_AI_SEMCONV_VERSION = "gen_ai.semconv.version"

# MCP & A2A extension attribute keys
MCP_METHOD_NAME = "mcp.method.name"
MCP_SERVER_NAME = "mcp.server.name"
MCP_TOOL_NAME = "mcp.tool.name"
A2A_TASK_ID = "a2a.task.id"
A2A_AGENT_URL = "a2a.agent.url"
A2A_TASK_STATE = "a2a.task.state"

REQUIRED_AGENT_ATTR_KEYS: tuple[str, ...] = (
    GEN_AI_OPERATION_NAME,
    GEN_AI_SYSTEM,
    GEN_AI_REQUEST_MODEL,
    GEN_AI_AGENT_NAME,
)


def _clean_attrs(raw: Mapping[str, Any], extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    merged: dict[str, Any] = {k: v for k, v in raw.items() if v is not None}
    if extra:
        for k, v in extra.items():
            if v is not None:
                merged[str(k)] = v
    merged.setdefault(GEN_AI_SEMCONV_VERSION, GENAI_SEMCONV_VERSION)
    return merged


def build_agent_span_attrs(
    agent_name: str,
    model: str,
    *,
    system: str = "google_genai",
    operation: str = "invoke_agent",
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    agent_id: str | None = None,
    conversation_id: str | None = None,
    response_model: str | None = None,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build OTel GenAI v0.1.0 attributes for an agent invocation span."""
    return _clean_attrs(
        {
            GEN_AI_OPERATION_NAME: operation,
            GEN_AI_SYSTEM: system,
            GEN_AI_REQUEST_MODEL: model,
            GEN_AI_RESPONSE_MODEL: response_model,
            GEN_AI_AGENT_NAME: agent_name,
            GEN_AI_AGENT_ID: agent_id,
            GEN_AI_CONVERSATION_ID: conversation_id,
            GEN_AI_USAGE_INPUT_TOKENS: input_tokens,
            GEN_AI_USAGE_OUTPUT_TOKENS: output_tokens,
        },
        extra,
    )


def build_tool_span_attrs(
    tool_name: str,
    *,
    agent_name: str | None = None,
    tool_call_id: str | None = None,
    system: str = "google_genai",
    model: str | None = None,
    operation: str = "execute_tool",
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build OTel GenAI v0.1.0 attributes for a tool execution span."""
    return _clean_attrs(
        {
            GEN_AI_OPERATION_NAME: operation,
            GEN_AI_SYSTEM: system,
            GEN_AI_REQUEST_MODEL: model,
            GEN_AI_AGENT_NAME: agent_name,
            GEN_AI_TOOL_NAME: tool_name,
            GEN_AI_TOOL_CALL_ID: tool_call_id,
        },
        extra,
    )


def build_mcp_span_attrs(
    method_name: str,
    *,
    server_name: str = "mcp-server-service",
    tool_name: str | None = None,
    system: str = "mcp",
    operation: str = "mcp.call",
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build OTel GenAI + MCP attributes for an MCP protocol span."""
    return _clean_attrs(
        {
            GEN_AI_OPERATION_NAME: operation,
            GEN_AI_SYSTEM: system,
            MCP_METHOD_NAME: method_name,
            MCP_SERVER_NAME: server_name,
            MCP_TOOL_NAME: tool_name,
            GEN_AI_TOOL_NAME: tool_name,
        },
        extra,
    )


def build_a2a_span_attrs(
    task_id: str,
    *,
    agent_name: str | None = None,
    agent_url: str | None = None,
    task_state: str | None = None,
    system: str = "a2a",
    operation: str = "a2a.task",
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build OTel GenAI + A2A attributes for an Agent-to-Agent task span."""
    return _clean_attrs(
        {
            GEN_AI_OPERATION_NAME: operation,
            GEN_AI_SYSTEM: system,
            A2A_TASK_ID: task_id,
            GEN_AI_AGENT_NAME: agent_name,
            A2A_AGENT_URL: agent_url,
            A2A_TASK_STATE: task_state,
        },
        extra,
    )


@dataclass(frozen=True)
class RecordedSpan:
    name: str
    attributes: dict[str, Any]
    recorded_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    backend: str = "noop"


class InMemorySpanCollector:
    """Offline test collector compatible with record_genai_span."""

    def __init__(self) -> None:
        self.spans: list[RecordedSpan] = []

    def record(self, name: str, attributes: Mapping[str, Any]) -> RecordedSpan:
        span = RecordedSpan(name=name, attributes=dict(attributes), backend="in_memory")
        self.spans.append(span)
        return span


def record_genai_span(
    tracer: Any,
    name: str,
    attrs: Mapping[str, Any],
) -> RecordedSpan:
    """Safely emit a GenAI span to a real OTel tracer, in-memory collector, or no-op."""
    clean = _clean_attrs(attrs)
    if tracer is None:
        return RecordedSpan(name=name, attributes=clean, backend="noop")

    if isinstance(tracer, InMemorySpanCollector) or callable(getattr(tracer, "record", None)):
        return tracer.record(name, clean)

    start_fn = getattr(tracer, "start_as_current_span", None)
    if callable(start_fn):
        try:
            with start_fn(name) as span:
                if hasattr(span, "set_attributes") and callable(span.set_attributes):
                    span.set_attributes(clean)
                elif hasattr(span, "set_attribute") and callable(span.set_attribute):
                    for key, value in clean.items():
                        span.set_attribute(key, value)
            return RecordedSpan(name=name, attributes=clean, backend="otel")
        except Exception:
            return RecordedSpan(name=name, attributes=clean, backend="fallback_noop")

    return RecordedSpan(name=name, attributes=clean, backend="noop")
