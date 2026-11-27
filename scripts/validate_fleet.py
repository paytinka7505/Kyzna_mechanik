"""Validate every vehicle/session against the live ML mock and local policy."""
import json
from pathlib import Path

import httpx
from pydantic import TypeAdapter

from app.config import get_settings
from app.domain import MLDiagnosis
from app.policy import decide


def main():
    settings = get_settings()
    raw = json.loads((settings.data_dir / "vehicles.json").read_text(encoding="utf-8"))
    vehicles = raw["vehicles"] if isinstance(raw, dict) else raw
    total = 0
    states = {}
    with httpx.Client(base_url=settings.ml_api_base_url, timeout=10) as client:
        for vehicle in vehicles:
            for item in vehicle["sessions"]:
                session_id = item if isinstance(item, str) else item["session_id"]
                response = client.post("/diagnose", json={"vehicle_id": vehicle["vehicle_id"], "session_id": session_id})
                response.raise_for_status()
                ml = TypeAdapter(MLDiagnosis).validate_python(response.json())
                decision = decide(ml, settings, vehicle)
                states[decision["state"]] = states.get(decision["state"], 0) + 1
                total += 1
    print(f"Validated {len(vehicles)} vehicles, {total} checks: {states}")


if __name__ == "__main__":
    main()
