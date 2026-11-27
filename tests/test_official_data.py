import json
from collections import Counter
from pathlib import Path

import pytest

from app.domain import MLDiagnosis
from app.vehicle_store import VehicleStore


pytestmark = pytest.mark.skipif(
    not Path("data/official/vehicles.json").exists(),
    reason="official task materials are not stored in the public repository",
)


def test_official_fleet_contract():
    root = Path("data/official")
    data = json.loads((root / "vehicles.json").read_text(encoding="utf-8"))
    assert data["synthetic"] is True
    assert len(data["vehicles"]) == 50
    sessions = [s for v in data["vehicles"] for s in v["sessions"]]
    assert len(sessions) == 195
    assert Counter(s["status"] for s in sessions) == {
        "normal": 111, "anomaly": 69, "check_failed": 15,
    }
    for session in sessions:
        fields = {k: session[k] for k in MLDiagnosis.model_fields}
        MLDiagnosis.model_validate(fields)


def test_official_vehicle_store():
    store = VehicleStore(Path("data/official"))
    assert len(store.list()) == 50
    example = store.public_vehicle(store.get("M333YK47"))
    assert example["engine_model"] == "ЯМЗ-236М2"
    assert example["sessions"] == ["S-0004", "S-0005", "S-0006"]
    store.validate_session("M333YK47", "S-0005")
