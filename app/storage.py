import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.domain import ToolError


SCHEMA = """
CREATE TABLE IF NOT EXISTS diagnoses (
    vehicle_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (vehicle_id, session_id)
);
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    state TEXT NOT NULL,
    payload TEXT NOT NULL,
    reasons TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    confirmed_at TEXT,
    warning_acknowledged INTEGER NOT NULL DEFAULT 0,
    warning_reasons TEXT NOT NULL DEFAULT '[]',
    requires_warning_ack INTEGER NOT NULL DEFAULT 0,
    inspection_id TEXT
);
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id TEXT NOT NULL,
    draft_id TEXT PRIMARY KEY,
    vehicle_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT,
    event_type TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS repair_steps (
    draft_id TEXT NOT NULL,
    step_number INTEGER NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (draft_id, step_number)
);
CREATE TABLE IF NOT EXISTS inspections (
    inspection_id TEXT PRIMARY KEY,
    conversation_id TEXT,
    vehicle_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    hypothesis TEXT NOT NULL,
    result TEXT NOT NULL CHECK(result IN ('match', 'mismatch')),
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS inspections_context
ON inspections(vehicle_id, session_id, hypothesis, created_at);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Storage:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.connect() as db:
            db.executescript(SCHEMA)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(drafts)")}
            for name, ddl in (
                ("warning_acknowledged", "INTEGER NOT NULL DEFAULT 0"),
                ("warning_reasons", "TEXT NOT NULL DEFAULT '[]'"),
                ("requires_warning_ack", "INTEGER NOT NULL DEFAULT 0"),
                ("inspection_id", "TEXT"),
            ):
                if name not in columns:
                    db.execute(f"ALTER TABLE drafts ADD COLUMN {name} {ddl}")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _time():
        return utcnow().isoformat()

    def save_diagnosis(self, payload: dict[str, Any]) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT INTO diagnoses(vehicle_id,session_id,payload,created_at) VALUES(?,?,?,?) "
                "ON CONFLICT(vehicle_id,session_id) DO UPDATE SET payload=excluded.payload,created_at=excluded.created_at",
                (payload["vehicle_id"], payload["session_id"], json.dumps(payload, ensure_ascii=False), self._time()),
            )

    def get_diagnosis(self, vehicle_id: str, session_id: str) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT payload FROM diagnoses WHERE vehicle_id=? AND session_id=?",
                (vehicle_id, session_id),
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def save_inspection(
        self, conversation_id: str | None, vehicle_id: str, session_id: str,
        hypothesis: str, result: str, note: str = "",
    ) -> dict[str, Any]:
        inspection = {
            "inspection_id": f"INS-{uuid.uuid4().hex[:10].upper()}",
            "vehicle_id": vehicle_id,
            "session_id": session_id,
            "hypothesis": hypothesis,
            "result": result,
            "note": note.strip(),
            "created_at": self._time(),
        }
        with self.connect() as db:
            db.execute(
                "INSERT INTO inspections(inspection_id,conversation_id,vehicle_id,session_id,"
                "hypothesis,result,note,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (
                    inspection["inspection_id"], conversation_id, vehicle_id, session_id,
                    hypothesis, result, inspection["note"], inspection["created_at"],
                ),
            )
        return inspection

    def latest_inspection(
        self, vehicle_id: str, session_id: str, hypothesis: str,
    ) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM inspections WHERE vehicle_id=? AND session_id=? AND hypothesis=? "
                "ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (vehicle_id, session_id, hypothesis),
            ).fetchone()
        return self._inspection_row(row) if row else None

    def inspection_by_id(self, inspection_id: str) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM inspections WHERE inspection_id=?", (inspection_id,)
            ).fetchone()
        return self._inspection_row(row) if row else None

    @staticmethod
    def _inspection_row(row) -> dict[str, Any]:
        return {
            "inspection_id": row["inspection_id"],
            "vehicle_id": row["vehicle_id"],
            "session_id": row["session_id"],
            "hypothesis": row["hypothesis"],
            "result": row["result"],
            "note": row["note"],
            "created_at": row["created_at"],
        }

    def create_draft(
        self, conversation_id: str, ticket: dict[str, Any], reasons: list[str],
        ttl_minutes: int, warnings: list[str] | None = None,
        requires_warning_ack: bool = False, inspection_id: str | None = None,
    ) -> dict[str, Any]:
        draft_id = f"DRF-{uuid.uuid4().hex[:10].upper()}"
        created = utcnow()
        warnings = warnings or []
        draft = {
            "draft_id": draft_id,
            "status": "AWAITING_CONFIRMATION",
            "ticket": ticket,
            "urgency_reasons": reasons,
            "warning_reasons": warnings,
            "requires_warning_ack": requires_warning_ack,
            "warning_acknowledged": False,
            "inspection": self.inspection_by_id(inspection_id) if inspection_id else None,
            "expires_at": (created + timedelta(minutes=ttl_minutes)).isoformat(),
        }
        with self.connect() as db:
            db.execute(
                "INSERT INTO drafts(draft_id,conversation_id,state,payload,reasons,created_at,expires_at,"
                "warning_acknowledged,warning_reasons,requires_warning_ack,inspection_id) "
                "VALUES(?,?,?,?,?,?,?,0,?,?,?)",
                (draft_id, conversation_id, "AWAITING_CONFIRMATION", json.dumps(ticket, ensure_ascii=False),
                 json.dumps(reasons, ensure_ascii=False), created.isoformat(), draft["expires_at"],
                 json.dumps(warnings, ensure_ascii=False), int(requires_warning_ack), inspection_id),
            )
        return draft

    def get_draft(self, draft_id: str) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM drafts WHERE draft_id=?", (draft_id,)).fetchone()
        if not row:
            return None
        return {
            "draft_id": draft_id,
            "conversation_id": row["conversation_id"],
            "status": row["state"],
            "ticket": json.loads(row["payload"]),
            "urgency_reasons": json.loads(row["reasons"]),
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "confirmed_at": row["confirmed_at"],
            "warning_acknowledged": bool(row["warning_acknowledged"]),
            "warning_reasons": json.loads(row["warning_reasons"] or "[]"),
            "requires_warning_ack": bool(row["requires_warning_ack"]),
            "inspection": self.inspection_by_id(row["inspection_id"]) if row["inspection_id"] else None,
        }

    def confirm_draft(
        self, draft_id: str, urgency: str | None = None,
        warning_acknowledged: bool = False,
    ) -> dict[str, Any]:
        draft = self.get_draft(draft_id)
        if not draft:
            raise ToolError("DRAFT_NOT_FOUND", "Черновик заявки не найден")
        if draft["status"] == "SUBMITTED":
            return draft
        if datetime.fromisoformat(draft["expires_at"]) < utcnow():
            raise ToolError("CONFIRMATION_EXPIRED", "Срок подтверждения черновика истёк")
        if draft["status"] != "AWAITING_CONFIRMATION":
            raise ToolError("CONFIRMATION_REQUIRED", "Черновик уже подтверждён")
        if draft["requires_warning_ack"] and not warning_acknowledged:
            raise ToolError(
                "WARNING_ACK_REQUIRED",
                "Подтвердите, что механик ознакомлен с предупреждением о качестве записи",
            )
        ticket = draft["ticket"]
        if urgency is not None:
            if urgency not in {"low", "medium", "high"}:
                raise ToolError("VALIDATION_ERROR", "Приоритет должен быть low, medium или high")
            ticket["urgency"] = urgency
        confirmed_at = self._time()
        with self.connect() as db:
            db.execute(
                "UPDATE drafts SET state='CONFIRMED',confirmed_at=?,payload=?,warning_acknowledged=? "
                "WHERE draft_id=? AND state='AWAITING_CONFIRMATION'",
                (confirmed_at, json.dumps(ticket, ensure_ascii=False), int(warning_acknowledged), draft_id),
            )
        return self.get_draft(draft_id)

    def save_ticket(self, draft_id: str, ticket_id: str, payload: dict[str, Any]) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT INTO tickets VALUES(?,?,?,?,?,?)",
                (ticket_id, draft_id, payload["vehicle_id"], payload["session_id"],
                 json.dumps(payload, ensure_ascii=False), self._time()),
            )
            db.execute("UPDATE drafts SET state='SUBMITTED' WHERE draft_id=?", (draft_id,))

    def ticket_by_draft(self, draft_id: str) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM tickets WHERE draft_id=?", (draft_id,)).fetchone()
        return self._ticket_row(row) if row else None

    def tickets_for_vehicle(self, vehicle_id: str) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM tickets WHERE vehicle_id=? ORDER BY created_at", (vehicle_id,)
            ).fetchall()
        return [self._ticket_row(r) for r in rows]

    @staticmethod
    def _ticket_row(row) -> dict[str, Any]:
        return {
            "ticket_id": row["ticket_id"], "draft_id": row["draft_id"],
            "vehicle_id": row["vehicle_id"], "session_id": row["session_id"],
            "created_at": row["created_at"], "payload": json.loads(row["payload"]),
        }

    def all_tickets(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute("SELECT * FROM tickets").fetchall()
        return [self._ticket_row(r) for r in rows]

    def audit(self, event_type: str, payload: dict[str, Any], conversation_id: str | None = None) -> None:
        safe = json.dumps(payload, ensure_ascii=False, default=str)
        with self.connect() as db:
            db.execute(
                "INSERT INTO audit(conversation_id,event_type,payload,created_at) VALUES(?,?,?,?)",
                (conversation_id, event_type, safe, self._time()),
            )

    def set_step(self, draft_id: str, step: int, done: bool) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT INTO repair_steps(draft_id,step_number,done,updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(draft_id,step_number) DO UPDATE SET done=excluded.done,updated_at=excluded.updated_at",
                (draft_id, step, int(done), self._time()),
            )

    def steps(self, draft_id: str) -> dict[int, bool]:
        with self.connect() as db:
            rows = db.execute("SELECT step_number,done FROM repair_steps WHERE draft_id=?", (draft_id,)).fetchall()
        return {r["step_number"]: bool(r["done"]) for r in rows}
