import itertools
import json
import os
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException

from app.domain import TicketPayload

app = FastAPI(title="Mock ТОиР API", version="1.0")
_counter = itertools.count(1)
_lock = threading.Lock()
_tickets = {}

DATA_DIR = Path(os.environ.get("DATA_DIR", "data/demo"))
with (DATA_DIR / "vehicles.json").open(encoding="utf-8") as fh:
    raw = json.load(fh)
VEHICLES = raw["vehicles"] if isinstance(raw, dict) else raw
BY_ID = {v["vehicle_id"]: v for v in VEHICLES}


@app.post("/tickets", status_code=201)
def create_ticket(payload: TicketPayload):
    vehicle = BY_ID.get(payload.vehicle_id)
    if not vehicle:
        raise HTTPException(404, "vehicle not found")
    sessions = [s if isinstance(s, str) else s["session_id"] for s in vehicle.get("sessions", [])]
    if payload.session_id not in sessions:
        raise HTTPException(404, "session not found")
    with _lock:
        ticket_id = f"TKT-{next(_counter):04d}"
        _tickets[ticket_id] = payload.model_dump()
    # Deliberately no list endpoint, matching the hackathon mock contract.
    return {"ticket_id": ticket_id, "status": "created"}


@app.get("/healthz")
def health():
    return {"status": "ok"}
