import hashlib
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.domain import DiagnoseRequest, MLDiagnosis

DATA_DIR = Path(__import__("os").environ.get("DATA_DIR", "data/demo"))
with (DATA_DIR / "vehicles.json").open(encoding="utf-8") as fh:
    raw = json.load(fh)
VEHICLES = raw["vehicles"] if isinstance(raw, dict) else raw
BY_ID = {v["vehicle_id"]: v for v in VEHICLES}
with (DATA_DIR / "fault_types.json").open(encoding="utf-8") as fh:
    faults = json.load(fh)
FAULT_ITEMS = faults["fault_types"] if isinstance(faults, dict) else faults
FAULTS = {f["code"]: f["title"] for f in FAULT_ITEMS}

app = FastAPI(title="Mock ML API", version="1.0")


class TicketLikeRequest(BaseModel):
    pass


def session_for(vehicle_id: str, session_id: str):
    vehicle = BY_ID.get(vehicle_id)
    if not vehicle:
        raise HTTPException(404, "vehicle not found")
    for session in vehicle.get("sessions", []):
        sid = session if isinstance(session, str) else session["session_id"]
        if sid == session_id:
            return vehicle, session if isinstance(session, dict) else {"session_id": sid}
    raise HTTPException(404, "session not found")


@app.post("/diagnose", response_model=MLDiagnosis)
def diagnose(request: DiagnoseRequest):
    vehicle, session = session_for(request.vehicle_id, request.session_id)
    if "scenario" not in session:
        # Deterministic behavior for customer-format string-only sessions.
        digest = hashlib.sha256(f"{request.vehicle_id}:{request.session_id}".encode()).digest()
        scenario = {"scenario": "normal"} if digest[0] % 4 else {
            "scenario": "anomaly", "anomaly_type": f"F{1 + digest[1] % 14:02d}",
            "anomaly_score": 0.75, "confidence": 0.90, "signal_quality": "good",
        }
    else:
        scenario = session
    if "status" in session:
        # Official hackathon format: a session already contains the exact ML response.
        fields = (
            "vehicle_id", "session_id", "status", "anomaly_type", "anomaly_title",
            "anomaly_score", "confidence", "signal_quality", "description", "model_version",
        )
        return {key: session[key] for key in fields}
    kind = scenario["scenario"]
    quality = scenario.get("signal_quality", "good")
    base = {
        "vehicle_id": request.vehicle_id, "session_id": request.session_id,
        "signal_quality": quality, "model_version": "mock-ml-1.0",
    }
    if kind == "check_failed":
        return {
            **base, "status": "check_failed", "anomaly_type": None, "anomaly_title": None,
            "anomaly_score": None, "confidence": None, "signal_quality": "bad",
            "description": "Запись непригодна для анализа",
        }
    if kind == "normal":
        return {
            **base, "status": "normal", "anomaly_type": None, "anomaly_title": None,
            "anomaly_score": scenario.get("anomaly_score", 0.06),
            "confidence": scenario.get("confidence", 0.95),
            "description": "Акустических отклонений не обнаружено",
        }
    code = scenario.get("anomaly_type", "F01")
    return {
        **base, "status": "anomaly", "anomaly_type": code,
        "anomaly_title": FAULTS.get(code, code),
        "anomaly_score": scenario.get("anomaly_score", 0.8),
        "confidence": scenario.get("confidence", 0.9),
        "description": f"Обнаружены акустические признаки: {FAULTS.get(code, code)}",
    }


@app.get("/healthz")
def health():
    return {"status": "ok", "vehicles": len(VEHICLES)}
