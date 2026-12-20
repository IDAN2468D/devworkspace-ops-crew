"""Phase 17 Track 6 tests: chaos injector prod guard, TTL expiry, and deterministic GameDay."""

from __future__ import annotations

import pytest

from evals.chaos_gameday import run_chaos_gameday
from services.ops_agent_service.chaos_injector import ChaosInjector
from services.ops_agent_service.service_catalog import ServiceCatalog
from shared.events import KafkaEventBus
from shared.events_topics import TOPIC_CHAOS_GAMEDAY_COMPLETED
from shared.schemas_phase17 import ChaosFaultConfig


def test_chaos_injector_disabled_by_default_and_blocked_in_prod() -> None:
    default_inj = ChaosInjector()
    assert default_inj.chaos_enabled is False
    with pytest.raises(PermissionError, match="disabled"):
        default_inj.enable_fault(ChaosFaultConfig(fault_type="mcp_timeout", target_service="mcp-server-service"))
    assert default_inj.maybe_inject("mcp-server-service", "mcp_timeout") is None

    prod_inj = ChaosInjector(chaos_enabled=True, app_env="prod")
    with pytest.raises(PermissionError, match="production"):
        prod_inj.enable_fault(ChaosFaultConfig(fault_type="llm_429", target_service="ops-agent-service"))
    with pytest.raises(PermissionError, match="production"):
        prod_inj.maybe_inject("ops-agent-service", "llm_429")


def test_chaos_injector_fault_types_and_ttl_expiration() -> None:
    now = 100.0
    inj = ChaosInjector(chaos_enabled=True, app_env="staging", clock=lambda: now)
    inj.enable_fault(ChaosFaultConfig(fault_type="mcp_timeout", target_service="mcp-server-service", ttl_seconds=10))
    inj.enable_fault(ChaosFaultConfig(fault_type="llm_429", target_service="ops-agent-service", ttl_seconds=30))
    inj.enable_fault(ChaosFaultConfig(fault_type="redis_disconnect", target_service="api-gateway", ttl_seconds=30))
    inj.enable_fault(ChaosFaultConfig(fault_type="dlq_flood", target_service="audit-service", ttl_seconds=30))

    with pytest.raises(TimeoutError, match="mcp_timeout"):
        inj.maybe_inject("mcp-server-service", "mcp_timeout")
    with pytest.raises(RuntimeError, match="429"):
        inj.maybe_inject("ops-agent-service", "llm_429")
    with pytest.raises(ConnectionError, match="redis_disconnect"):
        inj.maybe_inject("api-gateway", "redis_disconnect")
    flood = inj.maybe_inject("audit-service", "dlq_flood")
    assert flood is not None and flood["synthetic_messages"] == 25

    now = 115.0  # mcp_timeout expired
    assert inj.maybe_inject("mcp-server-service", "mcp_timeout") is None
    assert len(inj.active_faults()) == 3


def test_run_chaos_gameday_updates_catalog_and_blocks_prod() -> None:
    with pytest.raises(PermissionError, match="production"):
        run_chaos_gameday(app_env="prod")

    catalog = ServiceCatalog()
    bus = KafkaEventBus(service_name="gameday", enabled=False)
    cards = run_chaos_gameday(catalog=catalog, app_env="local", event_bus=bus)
    assert len(cards) == 4
    assert {c.fault_type for c in cards} == {"mcp_timeout", "llm_429", "redis_disconnect", "dlq_flood"}
    for card in cards:
        assert card.resilience_score == 100
        assert card.circuit_breaker_tripped is True
        assert card.fallback_succeeded is True
        assert card.zero_unhandled_exceptions is True
        assert card.mttr_ms >= 0.0
        assert card.target_service in catalog.gameday_scorecards

    assert len(bus.published_events) == 4
    assert all(topic == TOPIC_CHAOS_GAMEDAY_COMPLETED for topic, _ in bus.published_events)
