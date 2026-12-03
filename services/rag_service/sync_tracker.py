import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


def compute_sha256(content: str) -> str:
    """Compute a deterministic SHA-256 hex digest for document content."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


class SyncRecord(BaseModel):
    doc_id: str
    sha256_hash: str
    version: int = 1
    tenant_id: str = "default"
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class SyncDecision(BaseModel):
    status: Literal["created", "updated", "unchanged"]
    record: SyncRecord
    should_embed: bool
    old_hash: str | None = None


class IncrementalSyncTracker:
    """Tracks doc_id -> (sha256_hash, version, tenant_id) to skip redundant re-embedding."""

    def __init__(self, storage_path: Path | str | None = None) -> None:
        self._storage_path = Path(storage_path) if storage_path else None
        self._records: dict[str, SyncRecord] = {}
        self._load()

    def _load(self) -> None:
        if self._storage_path is None or not self._storage_path.exists():
            return
        try:
            raw = json.loads(self._storage_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for doc_id, item in raw.items():
                    self._records[doc_id] = SyncRecord.model_validate(item)
        except Exception:
            self._records = {}

    def _save(self) -> None:
        if self._storage_path is None:
            return
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {doc_id: rec.model_dump() for doc_id, rec in self._records.items()}
        self._storage_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def check_and_update(
        self,
        doc_id: str,
        content: str,
        tenant_id: str = "default",
    ) -> SyncDecision:
        """Compare incoming content hash against tracked state and update version if changed."""
        normalized_tenant = tenant_id.strip() or "default"
        digest = compute_sha256(content)
        existing = self._records.get(doc_id)

        if (
            existing is not None
            and existing.sha256_hash == digest
            and existing.tenant_id == normalized_tenant
        ):
            return SyncDecision(status="unchanged", record=existing, should_embed=False)

        if existing is not None:
            old_hash = existing.sha256_hash
            record = SyncRecord(
                doc_id=doc_id,
                sha256_hash=digest,
                version=existing.version + 1,
                tenant_id=normalized_tenant,
            )
            status: Literal["created", "updated", "unchanged"] = "updated"
        else:
            old_hash = None
            record = SyncRecord(
                doc_id=doc_id,
                sha256_hash=digest,
                version=1,
                tenant_id=normalized_tenant,
            )
            status = "created"

        self._records[doc_id] = record
        self._save()
        return SyncDecision(status=status, record=record, should_embed=True, old_hash=old_hash)

    def delete_record(self, doc_id: str) -> SyncRecord | None:
        """Remove a tracked document record and persist tracker state."""
        removed = self._records.pop(doc_id, None)
        if removed is not None:
            self._save()
        return removed

    def get_record(self, doc_id: str) -> SyncRecord | None:
        return self._records.get(doc_id)

    def get_tenant(self, doc_id: str) -> str:
        rec = self._records.get(doc_id)
        return rec.tenant_id if rec is not None else "default"

    def matches_tenant(self, doc_id: str, tenant_id: str = "default") -> bool:
        normalized = tenant_id.strip() or "default"
        return self.get_tenant(doc_id) == normalized

    def clear(self) -> None:
        self._records.clear()
        self._save()
