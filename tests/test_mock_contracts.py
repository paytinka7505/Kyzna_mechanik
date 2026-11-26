from fastapi.testclient import TestClient

from mocks.ml_api import app as ml_app
from mocks.toir_api import app as toir_app


def test_ml_three_statuses_and_404():
    client = TestClient(ml_app)
    normal = client.post("/diagnose", json={"vehicle_id": "А001АА777", "session_id": "S-01-01"})
    assert normal.status_code == 200
    assert normal.json()["anomaly_type"] is None
    anomaly = client.post("/diagnose", json={"vehicle_id": "А002АА777", "session_id": "S-02-01"})
    assert anomaly.status_code == 200
    assert anomaly.json()["anomaly_type"] == "F09"
    failed = client.post("/diagnose", json={"vehicle_id": "А003АА777", "session_id": "S-03-01"})
    assert failed.status_code == 200
    assert failed.json()["anomaly_score"] is None
    assert failed.json()["confidence"] is None
    assert client.post("/diagnose", json={"vehicle_id": "none", "session_id": "none"}).status_code == 404
    assert client.post("/diagnose", json={"vehicle_id": "А001АА777"}).status_code == 422


def test_toir_contract_and_confirmation_irrelevant_to_mock():
    client = TestClient(toir_app)
    payload = {
        "vehicle_id": "А002АА777", "session_id": "S-02-01", "anomaly_type": "F09",
        "conclusion": "test", "urgency": "high", "operations": ["inspect"],
        "spare_parts": [], "references": [{"manual": "536.3902150 РЭ", "pdf_page": 1}],
    }
    response = client.post("/tickets", json=payload)
    assert response.status_code == 201
    assert response.json()["status"] == "created"
    assert response.json()["ticket_id"].startswith("TKT-")
    payload["references"] = []
    assert client.post("/tickets", json=payload).status_code == 422
