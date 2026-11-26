"""Live smoke test for a running local demo."""
import sys

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


def main():
    client = httpx.Client(base_url=BASE, timeout=60)
    ready = client.get("/readyz"); ready.raise_for_status()
    assert ready.json()["vehicles"] == 50
    vehicles = client.get("/api/vehicles").json()["vehicles"]
    anomaly = next(v for v in vehicles if v["vehicle_id"] == "А002АА777")
    session = anomaly["sessions"][0]
    response = client.post("/api/chat", json={
        "message": "Получить результат диагностики", "conversation_id": "smoke-c1",
        "vehicle_id": anomaly["vehicle_id"], "session_id": session,
    })
    response.raise_for_status()
    result = response.json()
    diagnosis = next(c["data"] for c in result["cards"] if c["kind"] == "diagnosis")
    assert diagnosis["decision"]["can_create_ticket"] is True
    response = client.post("/api/chat", json={
        "message": "Оформи заявку на дефектовку", "conversation_id": "smoke-c1",
        "vehicle_id": anomaly["vehicle_id"], "session_id": session,
    })
    response.raise_for_status()
    draft = next(c["data"] for c in response.json()["cards"] if c["kind"] == "draft")
    assert draft["ticket"]["references"]
    blocked = client.post(f"/api/drafts/{draft['draft_id']}/submit")
    assert blocked.status_code in {409, 422}, blocked.text
    client.post(f"/api/drafts/{draft['draft_id']}/confirm").raise_for_status()
    ticket = client.post(f"/api/drafts/{draft['draft_id']}/submit")
    ticket.raise_for_status()
    assert ticket.json()["ticket_id"].startswith("TKT-")

    failed_vehicle = vehicles[2]
    failed = client.post("/api/chat", json={
        "message": "Получить результат диагностики", "conversation_id": "smoke-c3",
        "vehicle_id": failed_vehicle["vehicle_id"], "session_id": failed_vehicle["sessions"][0],
    }).json()
    failed_diag = next(c["data"] for c in failed["cards"] if c["kind"] == "diagnosis")
    assert failed_diag["decision"]["state"] == "RECORDING_FAILED"
    fleet = client.get("/api/fleet"); fleet.raise_for_status()
    assert len(fleet.json()["vehicles"]) == 50
    print("SMOKE OK: C1 diagnosis/RAG/ticket, C3 recording failure, fleet 50")


if __name__ == "__main__":
    main()
