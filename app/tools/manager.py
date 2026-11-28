import asyncio
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.config import Settings
from app.domain import MLDiagnosis, TicketPayload, ToolError
from app.integrations.clients import MLClient, ToirClient
from app.policy import DECISION_VERSION, calculate_priority, decide
from app.rag.retriever import ManualRetriever
from app.storage import Storage, utcnow
from app.tickets import has_repair_action
from app.vehicle_store import VehicleStore


TIMING_HYPOTHESIS = "F08_EARLY_INJECTION_TIMING"


class InspectionInput(BaseModel):
    vehicle_id: str
    session_id: str
    hypothesis: Literal["F08_EARLY_INJECTION_TIMING"] = TIMING_HYPOTHESIS
    result: Literal["match", "mismatch"]
    note: str = Field(default="", max_length=1000)


class DraftInput(BaseModel):
    vehicle_id: str
    session_id: str
    conclusion: str = Field(min_length=1, max_length=2000)
    operations: list[str] = Field(min_length=1)
    spare_parts: list[str] = Field(default_factory=list)
    references: list[dict[str, Any]] = Field(min_length=1)


class ToolManager:
    def __init__(
        self, settings: Settings, vehicles: VehicleStore, storage: Storage,
        retriever: ManualRetriever, ml_client: MLClient | None = None,
        toir_client: ToirClient | None = None,
    ):
        self.settings = settings
        self.vehicles = vehicles
        self.storage = storage
        self.retriever = retriever
        self.ml = ml_client or MLClient(settings.ml_api_base_url)
        self.toir = toir_client or ToirClient(settings.toir_api_base_url)

    async def dispatch(
        self, name: str, args: dict[str, Any], conversation_id: str,
        vehicle_id: str | None = None,
    ) -> dict[str, Any]:
        try:
            if name == "get_vehicle_info":
                data = self.get_vehicle_info(args["vehicle_id"])
            elif name == "run_diagnosis":
                data = await self.run_diagnosis(
                    args["vehicle_id"], args["session_id"], args.get("force_refresh", False)
                )
            elif name == "search_manual":
                data = self.search_manual(
                    conversation_id, vehicle_id, args["engine"], args["query"], args.get("top_k", 4)
                )
            elif name == "get_vehicle_history":
                data = await self.get_vehicle_history(
                    args["vehicle_id"], args.get("include_diagnoses", True)
                )
            elif name == "record_inspection":
                data = await self.record_inspection(
                    InspectionInput.model_validate(args), conversation_id
                )
            elif name == "draft_ticket":
                data = await self.draft_ticket(conversation_id, DraftInput.model_validate(args))
            elif name == "submit_ticket":
                data = await self.submit_ticket(args["draft_id"])
            elif name == "fleet_summary":
                data = await self.fleet_summary(args.get("refresh", False))
            else:
                raise ToolError("UNKNOWN_TOOL", f"Неизвестный инструмент: {name}")
            result = {"ok": True, "data": data}
        except (ToolError, KeyError, ValueError) as exc:
            if isinstance(exc, ToolError):
                error = exc
            else:
                error = ToolError("VALIDATION_ERROR", f"Некорректные аргументы инструмента: {exc}")
            result = error.as_dict()
        self.storage.audit(f"tool:{name}", {"args": args, "result": result}, conversation_id)
        return result

    def get_vehicle_info(self, vehicle_id: str) -> dict[str, Any]:
        return self.vehicles.public_vehicle(self.vehicles.get(vehicle_id))

    async def run_diagnosis(
        self, vehicle_id: str, session_id: str, force_refresh: bool = False
    ) -> dict[str, Any]:
        self.vehicles.validate_session(vehicle_id, session_id)
        if not force_refresh:
            cached = self.storage.get_diagnosis(vehicle_id, session_id)
            if cached and cached.get("decision_version") == DECISION_VERSION:
                return cached
        vehicle = self.vehicles.get(vehicle_id)
        ml = await self.ml.diagnose(vehicle_id, session_id)
        decision = decide(ml, self.settings, vehicle)
        result = {
            "vehicle_id": vehicle_id, "session_id": session_id,
            "engine_model": vehicle["engine_model"], "ml": ml.model_dump(),
            "decision": decision, "decision_version": DECISION_VERSION,
        }
        self.storage.save_diagnosis(result)
        return result

    def search_manual(
        self, conversation_id: str, vehicle_id: str | None,
        engine: str, query: str, top_k: int = 4,
    ) -> dict[str, Any]:
        if not vehicle_id:
            raise ToolError("VEHICLE_REQUIRED", "Сначала выберите ТС")
        expected = self.vehicles.get(vehicle_id)["engine_model"]
        if engine != expected:
            raise ToolError(
                "ENGINE_MISMATCH",
                f"Выбран двигатель {expected}; поиск по {engine} запрещён",
            )
        chunks = self.retriever.search(engine, query, top_k)
        self.retriever.register_evidence(conversation_id, chunks)
        return {
            "engine_group": self.vehicles.public_vehicle(self.vehicles.get(vehicle_id))["engine_group"],
            "index_version": "synthetic-demo" if self.retriever.demo_mode else "private-index",
            "demo": self.retriever.demo_mode,
            "chunks": chunks,
        }

    async def get_vehicle_history(
        self, vehicle_id: str, include_diagnoses: bool = True
    ) -> dict[str, Any]:
        sessions = self.vehicles.sessions(vehicle_id)
        checks = []
        if include_diagnoses:
            semaphore = asyncio.Semaphore(5)

            async def one(session_id):
                async with semaphore:
                    try:
                        return await self.run_diagnosis(vehicle_id, session_id)
                    except ToolError as exc:
                        return {
                            "session_id": session_id, "status": None, "anomaly_type": None,
                            "anomaly_score": None, "confidence": None,
                            "signal_quality": None, "error": exc.code,
                        }

            diagnoses = await asyncio.gather(*(one(s) for s in sessions))
            for item in diagnoses:
                if "ml" not in item:
                    checks.append(item)
                    continue
                ml = item["ml"]
                checks.append({
                    "session_id": item["session_id"], "status": ml["status"],
                    "anomaly_type": ml["anomaly_type"], "anomaly_score": ml["anomaly_score"],
                    "confidence": ml["confidence"], "signal_quality": ml["signal_quality"],
                    "decision_state": item["decision"]["state"], "error": None,
                })
        else:
            checks = [{"session_id": s} for s in sessions]
        tickets = [{
            "ticket_id": t["ticket_id"], "session_id": t["session_id"],
            "urgency": t["payload"]["urgency"], "created_at": t["created_at"],
        } for t in self.storage.tickets_for_vehicle(vehicle_id)]
        return {"vehicle_id": vehicle_id, "checks": checks, "tickets": tickets}

    async def record_inspection(
        self, data: InspectionInput, conversation_id: str | None = None,
    ) -> dict[str, Any]:
        self.vehicles.validate_session(data.vehicle_id, data.session_id)
        diagnosis = await self.run_diagnosis(data.vehicle_id, data.session_id)
        if (
            diagnosis["ml"].get("anomaly_type") != "F08"
            or not diagnosis["decision"].get("can_describe_defect")
        ):
            raise ToolError(
                "INSPECTION_NOT_APPLICABLE",
                "Сверка меток по гипотезе F08 недоступна для текущего результата диагностики",
            )
        inspection = self.storage.save_inspection(
            conversation_id, data.vehicle_id, data.session_id,
            data.hypothesis, data.result, data.note,
        )
        if data.result == "mismatch":
            inspection.update({
                "result_label": "метки не совпали",
                "hypothesis_status": "осмотр подтверждает проверку регулировки раннего впрыска",
                "next_action": "Можно рассмотреть регулировку только по применимой странице руководства.",
            })
        else:
            inspection.update({
                "result_label": "метки совпали",
                "hypothesis_status": "гипотеза раннего впрыска из-за смещения меток не подтверждена",
                "next_action": "Регулировку по этой гипотезе не назначать; причина F08 остаётся открытой.",
            })
        return inspection

    def _require_timing_inspection(
        self, diagnosis: dict[str, Any], operations: list[str],
        expected_inspection_id: str | None = None,
    ) -> dict[str, Any] | None:
        if diagnosis["ml"].get("anomaly_type") != "F08":
            return None

        def changes_timing(operation: str) -> bool:
            text = operation.lower()
            return (
                any(term in text for term in ("регулир", "опережен", "совмест", "метк"))
                and any(term in text for term in ("впрыск", "опережен", "метк", "муфт"))
            )

        if not any(changes_timing(operation) for operation in operations):
            return None
        vehicle_id = diagnosis["vehicle_id"]
        session_id = diagnosis["session_id"]
        inspection = self.storage.latest_inspection(vehicle_id, session_id, TIMING_HYPOTHESIS)
        if not inspection:
            raise ToolError(
                "INSPECTION_REQUIRED",
                "До заявки на регулировку зафиксируйте результат сверки меток: совпали или не совпали",
            )
        if expected_inspection_id and inspection["inspection_id"] != expected_inspection_id:
            raise ToolError(
                "INSPECTION_CHANGED",
                "Результат осмотра изменился: подготовьте и подтвердите новый черновик",
            )
        if inspection["result"] != "mismatch":
            raise ToolError(
                "INSPECTION_HYPOTHESIS_REJECTED",
                "Метки совпали: гипотеза смещения раннего впрыска не подтверждена. "
                "Регулировка не назначается; причина F08 остаётся открытой",
            )
        return inspection

    async def draft_ticket(self, conversation_id: str, data: DraftInput) -> dict[str, Any]:
        diagnosis = await self.run_diagnosis(data.vehicle_id, data.session_id)
        gate = diagnosis["decision"]
        if not gate["can_create_ticket"]:
            code = "CONFIDENCE_GATE_BLOCKED"
            message = "Текущий вердикт не допускает создание заявки"
            if gate["state"] == "RECORDING_FAILED":
                code = "RECORDING_GATE_BLOCKED"
                message = "Запись непригодна: заявка запрещена, требуется повторный замер"
            elif gate["state"] == "NORMAL":
                code = "NOT_ANOMALY"
                message = "Отклонений не обнаружено: заявка не требуется"
            elif gate["state"] == "MODEL_DATA_MISMATCH":
                code = "MODEL_DATA_MISMATCH"
                details = gate.get("engine_fault_mismatch") or {}
                message = details.get(
                    "message",
                    "Тип неисправности не подходит двигателю: это ошибка модели, заявка запрещена",
                )
            raise ToolError(code, message)

        engine = diagnosis["engine_model"]
        normalized_refs = []
        chunk_ids = []
        for ref in data.references:
            try:
                chunk = self.retriever.validate_reference(
                    conversation_id, engine, ref["chunk_id"], ref["manual"], int(ref["pdf_page"])
                )
            except KeyError as exc:
                raise ToolError("VALIDATION_ERROR", "Ссылка должна содержать chunk_id, manual и pdf_page") from exc
            chunk_ids.append(chunk["chunk_id"])
            normalized_refs.append({"manual": chunk["document"], "pdf_page": chunk["pdf_page"]})
        self.retriever.verify_operations(conversation_id, chunk_ids, data.operations)
        if not has_repair_action(data.operations):
            raise ToolError(
                "INSPECTION_ONLY",
                "Найденная процедура — осмотр или проверка, а не ремонт. "
                "Заявка в ТОиР не создаётся: выполните осмотр по чек-листу и оформите "
                "ремонт после результатов, если он потребуется.",
            )

        ml = MLDiagnosis.model_validate(diagnosis["ml"])
        inspection = self._require_timing_inspection(diagnosis, data.operations)
        urgency, reasons, _ = calculate_priority(ml)
        payload = TicketPayload(
            vehicle_id=data.vehicle_id, session_id=data.session_id,
            anomaly_type=ml.anomaly_type or "", conclusion=data.conclusion.strip(),
            urgency=urgency, operations=[op.strip() for op in data.operations if op.strip()],
            spare_parts=data.spare_parts, references=normalized_refs,
        )
        draft = self.storage.create_draft(
            conversation_id, payload.model_dump(), reasons, self.settings.draft_ttl_minutes,
            warnings=gate.get("reason_codes", []),
            requires_warning_ack=bool(gate.get("requires_warning_ack")),
            inspection_id=inspection["inspection_id"] if inspection else None,
        )
        return draft

    def confirm_ticket(
        self, draft_id: str, urgency: str | None = None,
        warning_acknowledged: bool = False,
    ) -> dict[str, Any]:
        return self.storage.confirm_draft(draft_id, urgency, warning_acknowledged)

    async def submit_ticket(self, draft_id: str) -> dict[str, Any]:
        existing = self.storage.ticket_by_draft(draft_id)
        if existing:
            return {
                "ticket_id": existing["ticket_id"], "status": "created",
                "vehicle_id": existing["vehicle_id"], "session_id": existing["session_id"],
                "created_at": existing["created_at"],
            }
        draft = self.storage.get_draft(draft_id)
        if not draft:
            raise ToolError("DRAFT_NOT_FOUND", "Черновик заявки не найден")
        if draft["status"] != "CONFIRMED":
            raise ToolError("CONFIRMATION_REQUIRED", "Сначала механик должен подтвердить состав заявки")
        if datetime.fromisoformat(draft["expires_at"]) < utcnow():
            raise ToolError("CONFIRMATION_EXPIRED", "Срок действия черновика истёк")
        ticket_data = draft["ticket"]
        diagnosis = await self.run_diagnosis(ticket_data["vehicle_id"], ticket_data["session_id"])
        if not diagnosis["decision"]["can_create_ticket"]:
            raise ToolError("DRAFT_GATE_CHANGED", "Состояние диагностики изменилось: отправка запрещена")
        inspection = draft.get("inspection")
        self._require_timing_inspection(
            diagnosis, ticket_data["operations"],
            expected_inspection_id=inspection["inspection_id"] if inspection else None,
        )
        payload = TicketPayload.model_validate(ticket_data)
        response = await self.toir.create_ticket(payload)
        self.storage.save_ticket(draft_id, response["ticket_id"], payload.model_dump())
        saved = self.storage.ticket_by_draft(draft_id)
        return {
            "ticket_id": response["ticket_id"], "status": "created",
            "vehicle_id": payload.vehicle_id, "session_id": payload.session_id,
            "created_at": saved["created_at"],
        }

    async def fleet_summary(self, refresh: bool = False) -> dict[str, Any]:
        semaphore = asyncio.Semaphore(8)

        async def latest(vehicle):
            sessions = self.vehicles.sessions(vehicle["vehicle_id"])
            if not sessions:
                return {"vehicle": vehicle, "diagnosis": None, "error": "NO_SESSIONS"}
            async with semaphore:
                try:
                    diagnosis = await self.run_diagnosis(vehicle["vehicle_id"], sessions[-1], refresh)
                    return {"vehicle": vehicle, "diagnosis": diagnosis, "error": None}
                except ToolError as exc:
                    return {"vehicle": vehicle, "diagnosis": None, "error": exc.code}

        rows = await asyncio.gather(*(latest(v) for v in self.vehicles.vehicles))
        result_rows = []
        counts = {
            "normal": 0, "attention": 0, "unrated": 0,
            "quarantine": 0, "in_repair": 0,
        }
        for row in rows:
            vehicle = row["vehicle"]
            tickets = self.storage.tickets_for_vehicle(vehicle["vehicle_id"])
            in_repair = bool(tickets)
            counts["in_repair"] += int(in_repair)
            diagnosis = row["diagnosis"]
            priority = None
            score = -1.0
            if not diagnosis:
                state, reason = "unrated", "Диагностика недоступна; состояние не оценено"
            else:
                decision = diagnosis["decision"]
                ml = MLDiagnosis.model_validate(diagnosis["ml"])
                if decision["state"] == "NORMAL":
                    state, reason = "normal", "Отклонений в последней записи не обнаружено"
                elif decision["state"] in {"PROBABLE_ANOMALY", "WARNING_ANOMALY"}:
                    priority, _, _ = calculate_priority(ml)
                    score = ml.anomaly_score or 0.0
                    if priority == "high":
                        state = "quarantine"
                    else:
                        state = "attention"
                    reason = f"{ml.anomaly_title}; приоритет {priority}"
                    if decision["state"] == "WARNING_ANOMALY":
                        reason += "; требуется подтверждение предупреждения"
                elif decision["state"] == "MODEL_DATA_MISMATCH":
                    state, reason = "unrated", "Ошибка модели: тип неисправности не подходит двигателю"
                elif decision["state"] in {"RECORDING_FAILED", "DATA_INCONSISTENT"}:
                    state, reason = "unrated", "Нет пригодной диагностики; состояние не оценено"
                else:
                    state, reason = "unrated", "Дефект не установлен; требуется повторный замер"
            counts[state] += 1
            result_rows.append({
                "vehicle_id": vehicle["vehicle_id"], "make": vehicle["make"],
                "model": vehicle["model"], "engine_model": vehicle["engine_model"],
                "fleet_state": state, "reason": reason, "priority": priority,
                "in_repair": in_repair, "ticket_ids": [t["ticket_id"] for t in tickets],
                "latest_session_id": diagnosis["session_id"] if diagnosis else None,
                "_sort_score": score,
            })
        order = {"quarantine": 0, "unrated": 1, "attention": 2, "normal": 3}
        result_rows.sort(key=lambda r: (order[r["fleet_state"]], -r["_sort_score"], r["vehicle_id"]))
        for row in result_rows:
            row.pop("_sort_score", None)
        return {"counts": counts, "vehicles": result_rows, "generated_at": utcnow().isoformat()}
