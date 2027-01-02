"""Phase 45 canonical Kafka topic constants for Pikud HaOref Alerts v2."""

TOPIC_OREF_ALERT_TRIGGERED = "oref.alert.triggered"
TOPIC_OREF_ALERT_CLEARED = "oref.alert.cleared"
TOPIC_OREF_POLLER_DEGRADED = "oref.poller.degraded"

PHASE45_OREF_TOPICS: tuple[str, ...] = (
    TOPIC_OREF_ALERT_TRIGGERED,
    TOPIC_OREF_ALERT_CLEARED,
    TOPIC_OREF_POLLER_DEGRADED,
)

__all__ = [
    "PHASE45_OREF_TOPICS",
    "TOPIC_OREF_ALERT_CLEARED",
    "TOPIC_OREF_ALERT_TRIGGERED",
    "TOPIC_OREF_POLLER_DEGRADED",
]
