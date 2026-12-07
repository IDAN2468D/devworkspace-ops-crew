import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Always keep unit/integration test runs isolated from local .env real MCP & outbound messaging credentials
_ISOLATED_TEST_ENV: dict[str, str] = {
    "USE_REAL_MCP": "false",
    "TELEGRAM_BOT_TOKEN": "",
    "TELEGRAM_CHAT_ID": "",
    "TELEGRAM_POLLING_ENABLED": "false",
    "TELEGRAM_EMAIL_NOTIFICATIONS_ENABLED": "false",
    "TELEGRAM_NOTIFICATION_EMAIL": "",
    "SLACK_WEBHOOK_URL": "",
    "WHATSAPP_ACCESS_TOKEN": "",
    "WHATSAPP_PHONE_NUMBER_ID": "",
    "WHATSAPP_VERIFY_TOKEN": "",
}
for _env_key, _env_val in _ISOLATED_TEST_ENV.items():
    os.environ[_env_key] = _env_val

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app import auth as app_auth  # noqa: E402
from app import db as app_db  # noqa: E402
from app import hitl as app_hitl  # noqa: E402
from app import main as app_main  # noqa: E402
from app.rag import DriveRAGStore  # noqa: E402
from app.tools import request_gmail_draft  # noqa: E402


@dataclass
class _FakeRunResult:
    content: str


class FakeOpsSupervisor:
    """Deterministic supervisor double that triggers a real HITL enqueue without network calls."""

    async def arun(self, prompt: str) -> _FakeRunResult:
        request_gmail_draft(
            to="recruiter@startup.io",
            subject="Re: Back End AI Engineer - Technical Interview",
            body="שלום, אשמח לתאם שיחת היכרות טכנית השבוע. תודה רבה, עידן כזם.",
        )
        return _FakeRunResult(
            content=f"בריף בוקר הוכן עבור: '{prompt}'. הופקדה טיוטת מייל אחת לאישור HITL."
        )


@pytest.fixture(autouse=True)
def _isolate_outbound_messaging_env(monkeypatch: pytest.MonkeyPatch):
    """Prevent tests from loading real Telegram/Slack/WhatsApp/Email credentials from local .env."""
    for key, val in _ISOLATED_TEST_ENV.items():
        monkeypatch.setenv(key, val)
    from services.notification_service.config import get_notification_settings

    get_notification_settings.cache_clear()
    yield
    get_notification_settings.cache_clear()


@pytest.fixture()
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Bind SQLAlchemy engine & SessionLocal to a fresh per-test SQLite file."""
    db_file = tmp_path / "test_hitl.db"
    test_engine = create_engine(
        f"sqlite:///{db_file}",
        future=True,
        connect_args={"check_same_thread": False},
    )
    TestSessionLocal = sessionmaker(
        bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    app_db.Base.metadata.create_all(bind=test_engine)

    monkeypatch.setattr(app_db, "engine", test_engine)
    monkeypatch.setattr(app_db, "SessionLocal", TestSessionLocal)
    monkeypatch.setattr(app_hitl, "get_session", lambda: TestSessionLocal())
    monkeypatch.setattr(app_auth, "get_session", lambda: TestSessionLocal())
    yield test_engine
    test_engine.dispose()


@pytest.fixture()
def isolated_rag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DriveRAGStore:
    """Provide an isolated ChromaDB store inside tmp_path."""
    store = DriveRAGStore(
        persist_dir=str(tmp_path / "chroma_test"),
        collection_name="test_specs",
    )
    monkeypatch.setattr(app_main, "drive_rag_store", store)
    return store


@pytest.fixture()
def api_client(
    isolated_db: Any,
    isolated_rag: DriveRAGStore,
    monkeypatch: pytest.MonkeyPatch,
) -> TestClient:
    """FastAPI TestClient with isolated DB, isolated ChromaDB, and FakeOpsSupervisor."""
    monkeypatch.setattr(app_main, "build_ops_supervisor", lambda _bundle: FakeOpsSupervisor())
    with TestClient(app_main.app) as client:
        yield client
