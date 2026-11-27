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

        chat = client.post("/api/chat", json={
            "message": "Оформи заявку", "conversation_id": "api-c1",
            "vehicle_id": "А002АА777", "session_id": "S-02-01",
        })
        assert chat.status_code == 200
        draft = next(c["data"] for c in chat.json()["cards"] if c["kind"] == "draft")
        assert draft["inspection"]["inspection_id"] == inspection_id
        draft_id = draft["draft_id"]

        assert client.post(f"/api/drafts/{draft_id}/submit").status_code == 409
        assert client.post(f"/api/drafts/{draft_id}/confirm").status_code == 200
        first = client.post(f"/api/drafts/{draft_id}/submit")
        second = client.post(f"/api/drafts/{draft_id}/submit")
        assert first.status_code == second.status_code == 200
        assert first.json()["ticket_id"] == second.json()["ticket_id"] == "TKT-0001"
        assert len(calls) == 1

    reopened = Storage(settings.database_path)
    assert reopened.latest_inspection(
        "А002АА777", "S-02-01", "F08_EARLY_INJECTION_TIMING",
    )["inspection_id"] == inspection_id
