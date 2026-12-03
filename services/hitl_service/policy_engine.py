from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml

DEFAULT_POLICIES_PATH = Path(__file__).with_name("policies.yaml")
DEFAULT_TTL_SECONDS = 1800


class RiskLevel(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


BLOCKED_AUTO_APPROVE_RISKS = frozenset({RiskLevel.HIGH, RiskLevel.CRITICAL})
HIGH_IMPACT_RISKS = frozenset({RiskLevel.HIGH, RiskLevel.CRITICAL})


@dataclass(frozen=True)
class ActionPolicyRule:
    risk_level: RiskLevel
    ttl_seconds: int
    allow_auto_approve: bool


@dataclass(frozen=True)
class PolicyEvaluation:
    action_type: str
    risk_level: RiskLevel
    ttl_seconds: int
    expires_at: datetime
    auto_approve_allowed: bool
    block_reason: str | None = None
    auto_approved_by_preference: bool = False


def _parse_risk(raw: Any) -> RiskLevel:
    value = str(raw or RiskLevel.MEDIUM.value).strip().upper()
    try:
        return RiskLevel(value)
    except ValueError:
        return RiskLevel.MEDIUM


def _parse_rule(raw: dict[str, Any], fallback: ActionPolicyRule) -> ActionPolicyRule:
    risk = _parse_risk(raw.get("risk_level", fallback.risk_level.value))
    ttl = max(1, int(raw.get("ttl_seconds", fallback.ttl_seconds)))
    # Hard security invariant: HIGH and CRITICAL risk actions are ALWAYS blocked from auto_approve.
    allow_auto = (
        False
        if risk in BLOCKED_AUTO_APPROVE_RISKS
        else bool(raw.get("allow_auto_approve", fallback.allow_auto_approve))
    )
    return ActionPolicyRule(risk_level=risk, ttl_seconds=ttl, allow_auto_approve=allow_auto)


def _preference_allows_auto_approve(
    action_type: str,
    risk_level: RiskLevel,
    learned_preferences: dict[str, Any] | None,
) -> bool:
    if risk_level != RiskLevel.LOW or not learned_preferences:
        return False
    if learned_preferences.get("auto_approve_low_risk") is True:
        return True
    allowed_actions = learned_preferences.get("auto_approve_actions") or []
    return action_type in allowed_actions


class HITLPolicyEngine:
    """Loads policies.yaml, classifies risk, enforces HIGH/CRITICAL auto_approve block, and computes TTL."""

    def __init__(self, policies_path: Path | str = DEFAULT_POLICIES_PATH) -> None:
        self.policies_path = Path(policies_path)
        self._default_rule = ActionPolicyRule(
            risk_level=RiskLevel.MEDIUM,
            ttl_seconds=DEFAULT_TTL_SECONDS,
            allow_auto_approve=True,
        )
        self._rules: dict[str, ActionPolicyRule] = {}
        self.reload()

    def reload(self) -> None:
        if not self.policies_path.exists():
            self._rules = {}
            return
        raw_data = yaml.safe_load(self.policies_path.read_text(encoding="utf-8")) or {}
        if not isinstance(raw_data, dict):
            self._rules = {}
            return

        default_cfg = raw_data.get("default")
        if isinstance(default_cfg, dict):
            self._default_rule = _parse_rule(default_cfg, self._default_rule)

        actions_cfg = raw_data.get("actions") or {}
        parsed: dict[str, ActionPolicyRule] = {}
        if isinstance(actions_cfg, dict):
            for action_type, rule_cfg in actions_cfg.items():
                if isinstance(rule_cfg, dict):
                    parsed[str(action_type)] = _parse_rule(rule_cfg, self._default_rule)
        self._rules = parsed

    def get_rule(self, action_type: str) -> ActionPolicyRule:
        return self._rules.get(action_type, self._default_rule)

    def classify_risk(self, action_type: str) -> RiskLevel:
        return self.get_rule(action_type).risk_level

    def evaluate(
        self,
        action_type: str,
        *,
        auto_approve: bool = False,
        now: datetime | None = None,
        ttl_override_seconds: int | None = None,
        learned_preferences: dict[str, Any] | None = None,
    ) -> PolicyEvaluation:
        rule = self.get_rule(action_type)
        ref_now = now or datetime.now(UTC)
        ttl_seconds = (
            max(1, int(ttl_override_seconds))
            if ttl_override_seconds is not None
            else rule.ttl_seconds
        )
        expires_at = ref_now + timedelta(seconds=ttl_seconds)

        # Defense-in-depth: HIGH and CRITICAL risks are unconditionally blocked from auto_approve.
        auto_allowed = rule.allow_auto_approve and rule.risk_level not in BLOCKED_AUTO_APPROVE_RISKS
        pref_approved = auto_allowed and _preference_allows_auto_approve(
            action_type, rule.risk_level, learned_preferences
        )
        block_reason: str | None = None
        if auto_approve and not auto_allowed:
            block_reason = (
                f"Auto-approve is blocked by policy for {rule.risk_level.value}-risk action '{action_type}'"
            )

        return PolicyEvaluation(
            action_type=action_type,
            risk_level=rule.risk_level,
            ttl_seconds=ttl_seconds,
            expires_at=expires_at,
            auto_approve_allowed=auto_allowed,
            block_reason=block_reason,
            auto_approved_by_preference=pref_approved,
        )


policy_engine = HITLPolicyEngine()
