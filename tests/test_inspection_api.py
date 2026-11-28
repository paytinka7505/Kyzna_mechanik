from fastapi.testclient import TestClient

from app.domain import MLDiagnosis
from app.integrations.clients import MLClient, ToirClient
from app.main import create_app
from app.storage import Storage


def test_f08_inspection_draft_confirmation_and_idempotent_submit_api(
    monkeypatch, settings,
):
    async def fake_diagnose(self, vehicle_id, session_id):
        return MLDiagnosis(
            vehicle_id=vehicle_id, session_id=session_id, status="anomaly",
            anomaly_type="F08", anomaly_title="Дизельная топливоподача",
            anomaly_score=0.86, confidence=0.86, signal_quality="good",
            description="test", model_version="test",
        )

    calls = []

    async def fake_create_ticket(self, payload):
        calls.append(payload)
        return {"ticket_id": "TKT-0001", "status": "created"}

    monkeypatch.setattr(MLClient, "diagnose", fake_diagnose)
    monkeypatch.setattr(ToirClient, "create_ticket", fake_create_ticket)

    with TestClient(create_app(settings)) as client:
        inspected = client.post("/api/inspections", json={
            "vehicle_id": "А002АА777", "session_id": "S-02-01",
            "hypothesis": "F08_EARLY_INJECTION_TIMING", "result": "mismatch",
            "conversation_id": "api-c1",
        })
        assert inspected.status_code == 200
        inspection_id = inspected.json()["inspection_id"]

        prepared = client.post("/api/drafts/prepare", json={
            "conversation_id": "api-c1",
            "vehicle_id": "А002АА777", "session_id": "S-02-01",
        })
        assert prepared.status_code == 200
        assert prepared.json()["planner"] == "deterministic-draft"
        draft = next(c["data"] for c in prepared.json()["cards"] if c["kind"] == "draft")
        assert draft["inspection"]["inspection_id"] == inspection_id
        draft_id = draft["draft_id"]

        assert client.post(f"/api/drafts/{draft_id}/submit").status_code == 409
        assert client.post(f"/api/drafts/{draft_id}/confirm").status_code == 200
        first = client.post(f"/api/drafts/{draft_id}/submit")
        second = client.post(f"/api/drafts/{draft_id}/submit")
        assert first.status_code == second.status_code == 200
        assert first.json()["ticket_id"] == second.json()["ticket_id"] == "TKT-0001"
        assert len(calls) == 1

        matched = client.post("/api/inspections", json={
            "vehicle_id": "А002АА777", "session_id": "S-02-01",
            "hypothesis": "F08_EARLY_INJECTION_TIMING", "result": "match",
            "conversation_id": "api-c1-match",
        })
        assert matched.status_code == 200
        blocked = client.post("/api/drafts/prepare", json={
            "vehicle_id": "А002АА777", "session_id": "S-02-01",
            "conversation_id": "api-c1-match",
        })
        assert blocked.status_code == 200
        assert not any(card["kind"] == "draft" for card in blocked.json()["cards"])
        assert "Метки совпали" in blocked.json()["reply"]

    reopened = Storage(settings.database_path)
    assert reopened.inspection_by_id(inspection_id)["result"] == "mismatch"
    assert reopened.latest_inspection(
        "А002АА777", "S-02-01", "F08_EARLY_INJECTION_TIMING",
    )["result"] == "match"


def test_warning_draft_is_prepared_deterministically_and_requires_ack(
    monkeypatch, settings,
):
    async def fake_diagnose(self, vehicle_id, session_id):
        return MLDiagnosis(
            vehicle_id=vehicle_id, session_id=session_id, status="anomaly",
            anomaly_type="F09", anomaly_title="Турбокомпрессор / наддув",
            anomaly_score=0.72, confidence=0.66, signal_quality="warning",
            description="test", model_version="test",
        )

    monkeypatch.setattr(MLClient, "diagnose", fake_diagnose)
    with TestClient(create_app(settings)) as client:
        prepared = client.post("/api/drafts/prepare", json={
            "vehicle_id": "А002АА777", "session_id": "S-02-01",
            "conversation_id": "api-warning",
        })
        assert prepared.status_code == 200
        draft = next(c for c in prepared.json()["cards"] if c["kind"] == "draft")["data"]
        assert draft["requires_warning_ack"] is True
        draft_id = draft["draft_id"]
        assert client.post(f"/api/drafts/{draft_id}/confirm", json={}).status_code == 409
        acknowledged = client.post(
            f"/api/drafts/{draft_id}/confirm",
            json={"warning_acknowledged": True},
        )
        assert acknowledged.status_code == 200
        assert acknowledged.json()["warning_acknowledged"] is True
