from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.domain import ToolError
from app.rag.engine_map import GROUP_MANUALS, engine_group


class VehicleStore:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        with (data_dir / "vehicles.json").open(encoding="utf-8") as fh:
            raw = json.load(fh)
        self.vehicles = raw["vehicles"] if isinstance(raw, dict) else raw
        self._by_id = {item["vehicle_id"]: item for item in self.vehicles}
        with (data_dir / "fault_types.json").open(encoding="utf-8") as fh:
            faults = json.load(fh)
        self.fault_types = faults["fault_types"] if isinstance(faults, dict) else faults

    def list(self) -> list[dict[str, Any]]:
        return [self.public_vehicle(v) for v in self.vehicles]

    def get(self, vehicle_id: str) -> dict[str, Any]:
        try:
            return self._by_id[vehicle_id]
        except KeyError as exc:
            raise ToolError("VEHICLE_NOT_FOUND", f"ТС {vehicle_id} не найдено") from exc

    def public_vehicle(self, vehicle: dict[str, Any]) -> dict[str, Any]:
        group = engine_group(vehicle["engine_model"])
        return {
            "vehicle_id": vehicle["vehicle_id"],
            "make": vehicle["make"],
            "model": vehicle["model"],
            "engine_model": vehicle["engine_model"],
            "engine_group": group,
            "manuals": [{"manual": m} for m in GROUP_MANUALS[group]],
            "sessions": [self.session_id(s) for s in vehicle.get("sessions", [])],
        }

    @staticmethod
    def session_id(session: str | dict[str, Any]) -> str:
        return session if isinstance(session, str) else session["session_id"]

    def sessions(self, vehicle_id: str) -> list[str]:
        return [self.session_id(s) for s in self.get(vehicle_id).get("sessions", [])]

    def validate_session(self, vehicle_id: str, session_id: str) -> None:
        if session_id not in self.sessions(vehicle_id):
            raise ToolError(
                "SESSION_NOT_FOUND_FOR_VEHICLE",
                f"Проверка {session_id} не относится к ТС {vehicle_id}",
            )
