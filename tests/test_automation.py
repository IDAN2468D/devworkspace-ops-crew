from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from services.scheduler_service import main as scheduler_main
from services.search_service import main as search_main


class _MockResponse:
    def __init__(self, json_data: dict[str, Any], status_code: int = 200) -> None:
        self._json_data = json_data
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}",
                request=httpx.Request("GET", "http://mock"),
                response=httpx.Response(self.status_code),
            )

    def json(self) -> dict[str, Any]:
        return self._json_data


@pytest.fixture()
def isolated_search_client():
    search_main.es_indexer._memory_indices.clear()
    with TestClient(search_main.app) as client:
        yield client


@pytest.fixture()
def isolated_scheduler_client():
    scheduler_main.jobs_store.clear()
    scheduler_main.jobs_store.update(scheduler_main.build_default_jobs())
    scheduler_main.event_bus.published_events.clear()
    scheduler_main.event_bus._local_subscribers.clear()
    with TestClient(scheduler_main.app) as client:
        yield client


def test_hybrid_search_rrf_combines_elasticsearch_and_rag(
    isolated_search_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    # Index 2 documents in Elasticsearch (in-memory backend)
    isolated_search_client.post(
        "/api/v1/search/specs/index",
        json={
            "doc_id": "doc_both",
            "title": "Kafka_Hybrid_Architecture.md",
            "project": "ops-crew",
            "content": "Kafka streaming and hybrid search architecture for microservices.",
        },
    )
    isolated_search_client.post(
        "/api/v1/search/specs/index",
        json={
            "doc_id": "doc_es_only",
            "title": "Kafka_Lexical_Only.md",
            "project": "ops-crew",
            "content": "Kafka topic partitioning and consumer group configuration.",
        },
    )

    rag_payload = {
        "query": "Kafka architecture",
        "results": [
            {
                "chunk_id": "doc_both::chunk_0",
                "title": "Kafka_Hybrid_Architecture.md",
                "project": "ops-crew",
                "text": "Semantic match for Kafka hybrid search architecture.",
                "distance": 0.12,
            },
            {
                "chunk_id": "doc_rag_only::chunk_0",
                "title": "Vector_Embeddings_Design.md",
                "project": "ops-crew",
                "text": "ChromaDB semantic vector retrieval design notes.",
                "distance": 0.25,
            },
        ],
    }

    class FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, url: str, params: dict[str, Any] | None = None) -> _MockResponse:
            assert url.endswith("/api/v1/rag/search")
            assert params is not None and params["q"] == "Kafka architecture"
            return _MockResponse(rag_payload)

    monkeypatch.setattr(search_main.httpx, "AsyncClient", FakeAsyncClient)

    resp = isolated_search_client.get(
        "/api/v1/search/hybrid",
        params={"q": "Kafka architecture", "project": "ops-crew", "top_k": 5},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["backends_used"] == ["elasticsearch", "rag"]
    assert body["total"] == 3

    hits = body["hits"]
    # doc_both appears at rank 1 in both ES and RAG -> highest RRF score (2 / 61)
    assert hits[0]["doc_id"] == "doc_both"
    assert hits[0]["sources"] == ["elasticsearch", "rag"]
    assert hits[0]["rrf_score"] == pytest.approx(round(2.0 / 61, 6))

    by_id = {h["doc_id"]: h for h in hits}
    assert by_id["doc_es_only"]["sources"] == ["elasticsearch"]
    assert by_id["doc_rag_only"]["sources"] == ["rag"]
    assert by_id["doc_both"]["rrf_score"] > by_id["doc_es_only"]["rrf_score"]
    assert by_id["doc_both"]["rrf_score"] > by_id["doc_rag_only"]["rrf_score"]


def test_hybrid_search_graceful_fallback_when_rag_unavailable(
    isolated_search_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    isolated_search_client.post(
        "/api/v1/search/specs/index",
        json={
            "doc_id": "doc_fallback",
            "title": "Resilient_Search_SPEC.md",
            "project": "ops-crew",
            "content": "Resilient hybrid search falls back to Elasticsearch when RAG is offline.",
        },
    )

    class FailingAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FailingAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, url: str, params: dict[str, Any] | None = None) -> _MockResponse:
            raise httpx.ConnectError("RAG service unreachable")

    monkeypatch.setattr(search_main.httpx, "AsyncClient", FailingAsyncClient)

    resp = isolated_search_client.get(
        "/api/v1/search/hybrid",
        params={"q": "Resilient Elasticsearch", "top_k": 5},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["backends_used"] == ["elasticsearch"]
    assert body["total"] == 1
    assert body["hits"][0]["doc_id"] == "doc_fallback"
    assert body["hits"][0]["sources"] == ["elasticsearch"]


def test_scheduler_list_default_jobs_and_health(isolated_scheduler_client: TestClient):
    health = isolated_scheduler_client.get("/health")
    assert health.status_code == 200
    assert health.json()["service"] == "scheduler-service"
    assert health.json()["jobs_count"] == 2

    resp = isolated_scheduler_client.get("/api/v1/scheduler/jobs")
    assert resp.status_code == 200
    job_ids = {j["job_id"] for j in resp.json()}
    assert job_ids == {"morning_brief", "drive_rag_sync"}


def test_scheduler_create_and_delete_custom_job(isolated_scheduler_client: TestClient):
    create_resp = isolated_scheduler_client.post(
        "/api/v1/scheduler/jobs",
        json={
            "job_id": "custom_ops_check",
            "name": "Custom Ops Check",
            "job_type": "ops_run",
            "interval_minutes": 30,
            "enabled": True,
            "payload": {"prompt": "Check open PRs"},
        },
    )
    assert create_resp.status_code == 200
    created = create_resp.json()
    assert created["job_id"] == "custom_ops_check"
    assert created["interval_minutes"] == 30

    # Duplicate job_id returns 409
    dup_resp = isolated_scheduler_client.post(
        "/api/v1/scheduler/jobs",
        json={
            "job_id": "custom_ops_check",
            "name": "Duplicate",
            "job_type": "ops_run",
            "interval_minutes": 15,
        },
    )
    assert dup_resp.status_code == 409

    # Delete custom job
    del_resp = isolated_scheduler_client.delete("/api/v1/scheduler/jobs/custom_ops_check")
    assert del_resp.status_code == 200
    assert del_resp.json() == {"deleted": True, "job_id": "custom_ops_check"}

    # Deleting again returns 404
    missing_resp = isolated_scheduler_client.delete("/api/v1/scheduler/jobs/custom_ops_check")
    assert missing_resp.status_code == 404


def test_scheduler_trigger_jobs_and_publish_kafka_events(
    isolated_scheduler_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    recorded_calls: list[tuple[str, dict[str, Any]]] = []

    class FakeSchedulerHttpClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeSchedulerHttpClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, json: dict[str, Any] | None = None) -> _MockResponse:
            recorded_calls.append((url, json or {}))
            if url.endswith("/api/v1/ops/run"):
                return _MockResponse(
                    {
                        "supervisor_output": "Morning brief generated successfully.",
                        "pending_actions": [],
                    }
                )
            if url.endswith("/api/v1/rag/ingest"):
                return _MockResponse({"doc_id": (json or {}).get("doc_id"), "chunks_indexed": 2})
            return _MockResponse({}, status_code=404)

    monkeypatch.setattr(scheduler_main.httpx, "AsyncClient", FakeSchedulerHttpClient)

    # Trigger morning_brief
    mb_resp = isolated_scheduler_client.post("/api/v1/scheduler/jobs/morning_brief/trigger")
    assert mb_resp.status_code == 200
    mb_job = mb_resp.json()
    assert mb_job["last_status"] == "succeeded"
    assert mb_job["last_run_at"] is not None
    assert mb_job["last_result"]["supervisor_output"] == "Morning brief generated successfully."

    # Trigger drive_rag_sync
    sync_resp = isolated_scheduler_client.post("/api/v1/scheduler/jobs/drive_rag_sync/trigger")
    assert sync_resp.status_code == 200
    sync_job = sync_resp.json()
    assert sync_job["last_status"] == "succeeded"
    assert sync_job["last_result"]["chunks_indexed"] == 2

    # Verify HTTP calls made to downstream services
    assert len(recorded_calls) == 2
    assert recorded_calls[0][0].endswith("/api/v1/ops/run")
    assert recorded_calls[1][0].endswith("/api/v1/rag/ingest")

    # Verify Kafka events published on scheduler.job.executed
    published = scheduler_main.event_bus.published_events
    assert len(published) == 2
    topics = [topic for topic, _ in published]
    assert topics == ["scheduler.job.executed", "scheduler.job.executed"]
    assert published[0][1].event_type == "scheduler.job.executed"
    assert published[0][1].payload["job_id"] == "morning_brief"
    assert published[0][1].payload["status"] == "succeeded"
    assert published[1][1].payload["job_id"] == "drive_rag_sync"
    assert published[1][1].payload["status"] == "succeeded"
