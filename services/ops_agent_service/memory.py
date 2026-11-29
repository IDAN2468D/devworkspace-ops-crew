import json
import logging
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)


class ConversationMemoryStore:
    """Conversation history & HITL decision preference store.

    Uses Redis when ``enabled=True`` and Redis is reachable, with automatic
    fallback to in-memory storage when ``enabled=False`` or Redis is unavailable.
    """

    def __init__(
        self,
        redis_url: str = "redis://redis:6379/0",
        enabled: bool = False,
        max_turns_per_session: int = 50,
        max_preferences: int = 100,
    ) -> None:
        self.redis_url = redis_url
        self.enabled = enabled
        self.max_turns_per_session = max_turns_per_session
        self.max_preferences = max_preferences
        self._redis: Any = None
        self._sessions: dict[str, list[dict[str, Any]]] = {}
        self._preferences: list[dict[str, Any]] = []

        if self.enabled:
            self._connect_redis()

    def _connect_redis(self) -> None:
        try:
            import redis

            client = redis.Redis.from_url(self.redis_url, decode_responses=True)
            client.ping()
            self._redis = client
            logger.info("Connected to Redis memory store at %s", self.redis_url)
        except Exception as exc:
            logger.warning("Redis unavailable (%s); falling back to in-memory store", exc)
            self._redis = None

    @property
    def backend(self) -> str:
        return "redis" if self._redis is not None else "memory"

    @staticmethod
    def _session_key(session_id: str) -> str:
        return f"ops:session:{session_id}:turns"

    @staticmethod
    def _preferences_key() -> str:
        return "ops:hitl:preferences"

    def append_turn(self, session_id: str, role: str, content: str) -> dict[str, Any]:
        """Append a conversation turn (user/assistant) for a given session."""
        turn: dict[str, Any] = {
            "role": role,
            "content": content,
            "timestamp": datetime.now(UTC).isoformat(),
        }
        if self._redis is not None:
            try:
                key = self._session_key(session_id)
                self._redis.rpush(key, json.dumps(turn, ensure_ascii=False))
                self._redis.ltrim(key, -self.max_turns_per_session, -1)
                return turn
            except Exception as exc:
                logger.warning("Redis append_turn failed (%s); falling back to memory", exc)
                self._redis = None

        turns = self._sessions.setdefault(session_id, [])
        turns.append(turn)
        if len(turns) > self.max_turns_per_session:
            del turns[: len(turns) - self.max_turns_per_session]
        return turn

    def get_history(self, session_id: str, limit: int = 10) -> list[dict[str, Any]]:
        """Return up to ``limit`` most recent turns for a session in chronological order."""
        if limit <= 0:
            return []

        if self._redis is not None:
            try:
                raw_items = self._redis.lrange(self._session_key(session_id), -limit, -1)
                return [json.loads(item) for item in raw_items]
            except Exception as exc:
                logger.warning("Redis get_history failed (%s); falling back to memory", exc)
                self._redis = None

        turns = self._sessions.get(session_id, [])
        return list(turns[-limit:])

    def clear_session(self, session_id: str) -> bool:
        """Delete all stored turns for ``session_id``."""
        if self._redis is not None:
            try:
                deleted = self._redis.delete(self._session_key(session_id))
                return bool(deleted)
            except Exception as exc:
                logger.warning("Redis clear_session failed (%s); falling back to memory", exc)
                self._redis = None

        return self._sessions.pop(session_id, None) is not None

    def record_hitl_decision(
        self,
        action_type: str,
        status: str,
        summary: str,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Record an approved/rejected HITL decision or manual feedback for preference learning."""
        entry: dict[str, Any] = {
            "action_type": action_type,
            "status": status,
            "summary": summary,
            "note": note or "",
            "timestamp": datetime.now(UTC).isoformat(),
        }
        if self._redis is not None:
            try:
                key = self._preferences_key()
                self._redis.rpush(key, json.dumps(entry, ensure_ascii=False))
                self._redis.ltrim(key, -self.max_preferences, -1)
                return entry
            except Exception as exc:
                logger.warning(
                    "Redis record_hitl_decision failed (%s); falling back to memory", exc
                )
                self._redis = None

        self._preferences.append(entry)
        if len(self._preferences) > self.max_preferences:
            del self._preferences[: len(self._preferences) - self.max_preferences]
        return entry

    def get_preferences(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return up to ``limit`` most recent learned HITL decisions/preferences."""
        if limit <= 0:
            return []

        if self._redis is not None:
            try:
                raw_items = self._redis.lrange(self._preferences_key(), -limit, -1)
                return [json.loads(item) for item in raw_items]
            except Exception as exc:
                logger.warning("Redis get_preferences failed (%s); falling back to memory", exc)
                self._redis = None

        return list(self._preferences[-limit:])

    def build_context_block(
        self,
        session_id: str,
        history_limit: int = 10,
        preferences_limit: int = 20,
    ) -> str:
        """Build a context block combining learned HITL preferences and recent session history."""
        preferences = self.get_preferences(limit=preferences_limit)
        history = self.get_history(session_id, limit=history_limit)

        if not preferences and not history:
            return ""

        sections: list[str] = []

        if preferences:
            pref_lines = [
                "[העדפות משתמש שנלמדו מהחלטות HITL קודמות — התחשב בהן לפני הצעת פעולות]:"
            ]
            for pref in preferences:
                status = str(pref.get("status", "")).upper()
                action_type = pref.get("action_type", "general")
                summary = pref.get("summary", "")
                note = pref.get("note", "")
                line = f"- [{status}] ({action_type}) {summary}".strip()
                if note:
                    line += f" | הערת משתמש: {note}"
                pref_lines.append(line)
            sections.append("\n".join(pref_lines))

        if history:
            clean_turns = [
                t
                for t in history
                if "RESOURCE_EXHAUSTED" not in str(t.get("content", ""))
                and "QuotaFailure" not in str(t.get("content", ""))
            ]
            if clean_turns:
                hist_lines = [f"[היסטוריית שיחה אחרונה עבור session '{session_id}']:"]
                for turn in clean_turns:
                    role = turn.get("role", "user")
                    content = turn.get("content", "")
                    hist_lines.append(f"{role}: {content}")
                sections.append("\n".join(hist_lines))

        return "\n\n".join(sections)
