"""Live smoke test for a running demo using whatever fleet DATA_DIR contains."""
import sys
import uuid

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


def chat(client, vehicle, session, message, conversation):
    response = client.post("/api/chat", json={
        "message": message, "conversation_id": conversation,
        "vehicle_id": vehicle, "session_id": session,
    }, timeout=90)
    response.raise_for_status()
    return response.json()


def diagnosis_card(result):
    return next(c["data"] for c in result["cards"] if c["kind"] == "diagnosis")


def main():
    run_id = uuid.uuid4().hex[:8]
    client = httpx.Client(base_url=BASE, timeout=60)
    ready = client.get("/readyz"); ready.raise_for_status()
    assert ready.json()["vehicles"] == 50
    vehicles = client.get("/api/vehicles").json()["vehicles"]
    eligible = failed = None
    for vehicle in vehicles:
        for session in reversed(vehicle["sessions"]):
            result = chat(client, vehicle["vehicle_id"], session, "Получить результат диагностики", f"scan-{run_id}")
            diagnosis = diagnosis_card(result)
            if eligible is None and diagnosis["decision"]["can_create_ticket"]:
                eligible = (vehicle["vehicle_id"], session, diagnosis)
            if failed is None and diagnosis["decision"]["state"] == "RECORDING_FAILED":
                failed = (vehicle["vehicle_id"], session, diagnosis)
            if eligible and failed:
                break
        if eligible and failed:
            break
    assert eligible, "No ticket-eligible anomaly found"
    assert failed, "No check_failed/bad scenario found"

    vehicle_id, session, diagnosis = eligible
    if diagnosis["ml"]["anomaly_type"] == "F08":
        inspected = client.post("/api/inspections", json={
            "vehicle_id": vehicle_id, "session_id": session,
            "hypothesis": "F08_EARLY_INJECTION_TIMING", "result": "mismatch",
            "conversation_id": f"c1-{run_id}",
        })
        inspected.raise_for_status()
    result = chat(client, vehicle_id, session, "Оформи заявку на дефектовку", f"c1-{run_id}")
    draft = next(c["data"] for c in result["cards"] if c["kind"] == "draft")
    assert draft["ticket"]["references"]
    blocked = client.post(f"/api/drafts/{draft['draft_id']}/submit")
    assert blocked.status_code in {409, 422}, blocked.text
    client.post(f"/api/drafts/{draft['draft_id']}/confirm").raise_for_status()
    ticket = client.post(f"/api/drafts/{draft['draft_id']}/submit")
    ticket.raise_for_status()
    ticket_id = ticket.json()["ticket_id"]
    assert ticket_id.startswith("TKT-")
    repeated = client.post(f"/api/drafts/{draft['draft_id']}/submit")
    repeated.raise_for_status()
    assert repeated.json()["ticket_id"] == ticket_id

    fleet = client.get("/api/fleet"); fleet.raise_for_status()
    assert len(fleet.json()["vehicles"]) == 50
    print(f"SMOKE OK: C1 {vehicle_id}/{session} ticket={ticket_id}; C3 {failed[0]}/{failed[1]}; fleet=50")


if __name__ == "__main__":
    main()
