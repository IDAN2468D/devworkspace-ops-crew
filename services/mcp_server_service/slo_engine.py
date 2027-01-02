"""Phase 46 deterministic SLO burn-rate calculator and blameless postmortem generator."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from shared.schemas_phase46_slo import (
    FAST_BURN_THRESHOLD,
    MAX_WINDOW_HOURS,
    POSTMORTEM_DISCLAIMER,
    SLO_INVALID_INPUT,
    SLO_WINDOW_EXCEEDED,
    SLOW_BURN_THRESHOLD,
    ActionItemDraft,
    AlertTier,
    IncidentTimelineEvent,
    PostmortemDraft,
    SLOBurnSnapshot,
    SLOPostmortemError,
    wrap_untrusted_evidence,
)


def validate_window_hours(raw_hours: Any) -> int:
    """Strictly parse window_hours in [1, MAX_WINDOW_HOURS] (400 SLO_WINDOW_EXCEEDED)."""
    if isinstance(raw_hours, (bool, float)):
        raise SLOPostmortemError(
            f"{SLO_INVALID_INPUT}: invalid window_hours type '{type(raw_hours).__name__}'.",
            code=SLO_INVALID_INPUT,
            status_code=400,
        )
    if isinstance(raw_hours, int):
        val = raw_hours
    elif isinstance(raw_hours, str) and raw_hours.strip() and re.fullmatch(r"[+-]?\d+", raw_hours.strip()):
        val = int(raw_hours.strip())
    else:
        raise SLOPostmortemError(
            f"{SLO_INVALID_INPUT}: invalid window_hours '{raw_hours}'.",
            code=SLO_INVALID_INPUT,
            status_code=400,
        )
    if val <= 0:
        raise SLOPostmortemError(
            f"{SLO_INVALID_INPUT}: window_hours must be >= 1 (got {val}).",
            code=SLO_INVALID_INPUT,
            status_code=400,
        )
    if val > MAX_WINDOW_HOURS:
        raise SLOPostmortemError(
            f"{SLO_WINDOW_EXCEEDED}: window_hours {val} exceeds MAX_WINDOW_HOURS={MAX_WINDOW_HOURS}.",
            code=SLO_WINDOW_EXCEEDED,
            status_code=400,
        )
    return val


def classify_burn_tier(
    burn_rate_5m: float,
    burn_rate_1h: float,
    burn_rate_30m: float,
    burn_rate_6h: float,
) -> tuple[AlertTier, float]:
    """Classify multi-window burn rate using Google SRE fast (14.4x) and slow (6.0x) gates."""
    if burn_rate_1h >= FAST_BURN_THRESHOLD and burn_rate_5m >= FAST_BURN_THRESHOLD:
        return "fast", round(max(burn_rate_1h, burn_rate_5m), 2)
    if burn_rate_6h >= SLOW_BURN_THRESHOLD and burn_rate_30m >= SLOW_BURN_THRESHOLD:
        return "slow", round(max(burn_rate_6h, burn_rate_30m), 2)
    return "none", round(max(burn_rate_1h, burn_rate_6h), 2)


def compute_burn_snapshot(slo_row: dict[str, Any], *, window_hours: int = 1) -> SLOBurnSnapshot:
    """Compute deterministic error budget remaining and multi-window burn rates."""
    hours = validate_window_hours(window_hours)
    target_pct = max(0.0, min(100.0, float(slo_row.get("slo_target_pct", 99.9))))
    budget_fraction = max(1e-6, 1.0 - (target_pct / 100.0))

    err_5m = max(0.0, float(slo_row.get("error_ratio_5m", 0.0)))
    err_1h = max(0.0, float(slo_row.get("error_ratio_1h", 0.0)))
    err_30m = max(0.0, float(slo_row.get("error_ratio_30m", 0.0)))
    err_6h = max(0.0, float(slo_row.get("error_ratio_6h", 0.0)))
    err_30d = max(0.0, float(slo_row.get("error_ratio_30d", err_6h * (hours / 720.0))))

    br_5m = round(err_5m / budget_fraction, 2)
    br_1h = round(err_1h / budget_fraction, 2)
    br_30m = round(err_30m / budget_fraction, 2)
    br_6h = round(err_6h / budget_fraction, 2)
    tier, effective_burn = classify_burn_tier(br_5m, br_1h, br_30m, br_6h)

    availability_pct = round(max(0.0, min(100.0, (1.0 - err_30d) * 100.0)), 4)
    consumed_pct = (err_30d / budget_fraction) * 100.0
    remaining_pct = round(max(0.0, min(100.0, 100.0 - consumed_pct)), 2)
    exhaustion_hours = round((remaining_pct / 100.0) * 720.0 / effective_burn, 1) if effective_burn > 0 else None

    return SLOBurnSnapshot(
        service=str(slo_row.get("service") or "unknown"),
        tenant_id=str(slo_row.get("tenant_id") or "default"),
        slo_target_pct=target_pct,
        availability_pct=availability_pct,
        error_budget_remaining_pct=remaining_pct,
        window_hours=hours,
        burn_rate_5m=br_5m,
        burn_rate_1h=br_1h,
        burn_rate_30m=br_30m,
        burn_rate_6h=br_6h,
        burn_rate=effective_burn,
        alert_tier=tier,
        exhaustion_hours=exhaustion_hours,
        updated_at=str(slo_row.get("updated_at") or datetime.now(UTC).isoformat()),
    )


def build_postmortem_draft(
    *,
    incident: dict[str, Any],
    timeline_events: list[IncidentTimelineEvent],
    action_items: list[ActionItemDraft],
    burn_snapshot: SLOBurnSnapshot | None,
    evidence_sanitized: str = "",
    evidence_masked: list[str] | None = None,
) -> PostmortemDraft:
    """Build a deterministic blameless postmortem draft with mandatory human-review disclaimer."""
    inc_id = str(incident["incident_id"])
    service = str(incident.get("service") or "unknown")
    severity = str(incident.get("severity") or "sev2")
    tenant_id = str(incident.get("tenant_id") or "default")

    masked: list[str] = list(dict.fromkeys(evidence_masked or []))
    for ev in timeline_events:
        for tag in ev.masked_entities:
            if tag not in masked:
                masked.append(tag)

    timeline_lines = [f"- [{ev.ts}] ({ev.kind}) {ev.summary}" for ev in timeline_events]
    if evidence_sanitized.strip():
        timeline_lines.append(f"- [supplied_evidence] {evidence_sanitized.strip()}")
    combined_evidence = "\n".join(timeline_lines) or "No incident evidence recorded yet."

    burn_note = (
        f"burn_rate={burn_snapshot.burn_rate}x (tier={burn_snapshot.alert_tier}), "
        f"remaining_budget={burn_snapshot.error_budget_remaining_pct}%"
        if burn_snapshot is not None
        else "burn_rate unavailable"
    )
    summary = (
        f"Blameless draft for {incident.get('title') or inc_id} on service '{service}' "
        f"({severity}); {burn_note}."
    )
    factors = [
        f"Observed {len(timeline_events)} sanitized timeline event(s) within tenant '{tenant_id}'.",
        f"Error budget status at draft time: {burn_note}.",
        "Automated safeguards prevented unapproved writes or alert suppression.",
    ]
    return PostmortemDraft(
        postmortem_id=f"pm-{inc_id}",
        incident_id=inc_id,
        tenant_id=tenant_id,
        service=service,
        severity=severity,
        summary=summary,
        root_cause_hypothesis=str(incident.get("root_cause_hypothesis") or "Pending human SRE investigation."),
        contributing_factors=factors,
        timeline_events=timeline_events,
        burn_snapshot=burn_snapshot,
        action_items=action_items,
        untrusted_data=wrap_untrusted_evidence(combined_evidence),
        masked_entities=masked,
        disclaimer=POSTMORTEM_DISCLAIMER,
        generated_at=datetime.now(UTC).isoformat(),
    )


__all__ = [
    "build_postmortem_draft",
    "classify_burn_tier",
    "compute_burn_snapshot",
    "validate_window_hours",
]
