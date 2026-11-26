import re
from typing import Any

from app.rag.fault_queries import FAULT_QUERIES
from app.tools.manager import ToolManager


class LocalAgent:
    """Deterministic OFFLINE demo planner. Production uses LLM tool selection."""

    def __init__(self, tools: ToolManager):
        self.tools = tools

    async def handle(
        self, conversation_id: str, vehicle_id: str | None, session_id: str | None,
        message: str, detail_mode: str = "brief",
    ) -> dict[str, Any]:
        text = message.lower().strip()
        cards = []
        events = []

        async def call(name, args):
            result = await self.tools.dispatch(name, args, conversation_id, vehicle_id)
            events.append({"name": name, "ok": result["ok"]})
            return result

        if "парк" in text or "сводк" in text or "главный механик" in text:
            result = await call("fleet_summary", {})
            if not result["ok"]:
                return self._error(result, cards, events)
            cards.append({"kind": "fleet", "data": result["data"]})
            c = result["data"]["counts"]
            return self._result(
                f"Парк: норма — {c['normal']}, требует внимания — {c['attention']}, "
                f"карантин — {c['quarantine']}, в ремонте/по заявке — {c['in_repair']}.",
                cards, events,
            )

        if "истори" in text or "график" in text or "раньше" in text:
            if not vehicle_id:
                return self._result("Сначала выберите ТС.", cards, events)
            result = await call("get_vehicle_history", {"vehicle_id": vehicle_id})
            if not result["ok"]:
                return self._error(result, cards, events)
            cards.append({"kind": "history", "data": result["data"]})
            return self._result("История проверок и созданных заявок показана ниже.", cards, events)

        if "диагност" in text or "получить результат" in text or "что с машиной" in text:
            if not vehicle_id or not session_id:
                return self._result("Выберите ТС и проверку.", cards, events)
            result = await call("run_diagnosis", {"vehicle_id": vehicle_id, "session_id": session_id})
            if not result["ok"]:
                return self._error(result, cards, events)
            diagnosis = result["data"]
            cards.append({"kind": "diagnosis", "data": diagnosis})
            reply = self.diagnosis_text(diagnosis)
            if diagnosis["decision"]["can_describe_defect"]:
                code = diagnosis["ml"]["anomaly_type"]
                query = FAULT_QUERIES.get(code, "общая дефектовка узла") + " общая дефектовка узла"
                found = await call("search_manual", {
                    "engine": diagnosis["engine_model"], "query": query, "top_k": 2,
                })
                if found["ok"]:
                    reply += "\n\n" + self.manual_answer(found["data"], detailed=detail_mode == "detailed")
                else:
                    reply += "\n\nПодходящей процедуры в руководстве не найдено. Рекомендую дефектовку."
            return self._result(reply, cards, events)

        if "заявк" in text or "дефектовк" in text and "оформи" in text:
            if not vehicle_id or not session_id:
                return self._result("Выберите ТС и проверку.", cards, events)
            diagnosis_result = await call("run_diagnosis", {"vehicle_id": vehicle_id, "session_id": session_id})
            if not diagnosis_result["ok"]:
                return self._error(diagnosis_result, cards, events)
            diagnosis = diagnosis_result["data"]
            cards.append({"kind": "diagnosis", "data": diagnosis})
            if not diagnosis["decision"]["can_create_ticket"]:
                return self._result(
                    self.diagnosis_text(diagnosis) + "\n\nЗаявка при текущем результате запрещена.",
                    cards, events,
                )
            code = diagnosis["ml"]["anomaly_type"]
            query = FAULT_QUERIES.get(code, "") + " общая дефектовка узла внешний осмотр"
            found = await call("search_manual", {
                "engine": diagnosis["engine_model"], "query": query, "top_k": 2,
            })
            if not found["ok"]:
                return self._result(
                    "В руководстве этого двигателя не найдено подходящей процедуры. "
                    "Рекомендую дефектовку, но заявку без проверенной ссылки не отправляю.",
                    cards, events,
                )
            chunk = found["data"]["chunks"][0]
            operations = self.extract_steps(chunk["excerpt"])
            if not operations:
                return self._result("Не удалось подтвердить операции текстом источника. Заявка не создана.", cards, events)
            draft = await call("draft_ticket", {
                "vehicle_id": vehicle_id, "session_id": session_id,
                "conclusion": (
                    f"Вероятное отклонение: {diagnosis['ml']['anomaly_title']}. "
                    "Требуется дефектовка по указанному источнику; отклонение не считается окончательно подтверждённым."
                ),
                "operations": operations, "spare_parts": [],
                "references": [{
                    "chunk_id": chunk["chunk_id"], "manual": chunk["manual"],
                    "pdf_page": chunk["pdf_page"],
                }],
            })
            if not draft["ok"]:
                return self._error(draft, cards, events)
            cards.append({"kind": "draft", "data": draft["data"]})
            return self._result(
                "Проект заявки готов. Проверьте состав и нажмите «Подтвердить и отправить».",
                cards, events,
            )

        if not vehicle_id:
            return self._result("Сначала выберите ТС: ответ ищется только по его двигателю.", cards, events)
        vehicle = self.tools.vehicles.get(vehicle_id)
        query = message
        if "перегн" in text or "своим ходом" in text:
            query = "ограничения эксплуатации перегон своим ходом безопасность повреждение"
        found = await call("search_manual", {
            "engine": vehicle["engine_model"], "query": query, "top_k": 4,
        })
        if not found["ok"]:
            return self._result(
                f"В руководствах для двигателя {vehicle['engine_model']} подтверждённый ответ не найден. "
                "Не буду использовать норматив другого двигателя. Рекомендую дефектовку или консультацию ОТК.",
                cards, events,
            )
        prefix = ""
        if "перегн" in text or "своим ходом" in text:
            prefix = (
                "Прямого общего разрешения на перегон при любой аномалии в найденном фрагменте нет. "
                "Отсутствие запрета не считаю разрешением; решение принимает главный механик/ОТК.\n\n"
            )
        return self._result(
            prefix + self.manual_answer(found["data"], detailed=detail_mode == "detailed"),
            cards, events,
        )

    @staticmethod
    def diagnosis_text(data: dict[str, Any]) -> str:
        ml = data["ml"]
        state = data["decision"]["state"]
        if state == "RECORDING_FAILED":
            return (
                "Запись непригодна. Состояние двигателя НЕ оценено. "
                "Повторите замер без посторонних шумов. Диагноз и заявка запрещены."
            )
        if state == "DATA_INCONSISTENT":
            return "Сервис вернул некорректный результат. Состояние не оценено; повторите запрос."
        if state == "NORMAL":
            return "В этой записи отклонений не обнаружено. Это не гарантия отсутствия других неисправностей."
        if state in {"UNCERTAIN", "INSUFFICIENT_CONFIDENCE"}:
            confidence = ml.get("confidence")
            value = f"{confidence:.2f}" if confidence is not None else "нет данных"
            return (
                f"Модель уверенно дефект не установила: confidence={value}, "
                f"качество записи — {ml['signal_quality']}. Требуется новая запись. "
                "Заявка до подтверждающей диагностики не создаётся."
            )
        return (
            f"Наблюдения: есть акустические признаки вероятного отклонения «{ml['anomaly_title']}» "
            f"({ml['anomaly_type']}), score={ml['anomaly_score']:.2f}, confidence={ml['confidence']:.2f}.\n"
            "Это не окончательный диагноз: требуется проверка на автомобиле."
        )

    @staticmethod
    def extract_steps(text: str) -> list[str]:
        cleaned = re.sub(r"\s+", " ", text)
        matches = list(re.finditer(r"(?:^|\s)(\d+)\.\s+", cleaned))
        steps = []
        for i, match in enumerate(matches):
            start = match.start(1)
            end = matches[i + 1].start(1) if i + 1 < len(matches) else len(cleaned)
            step = cleaned[start:end].strip()
            if len(step) > 3:
                steps.append(step)
        return steps[:8]

    def manual_answer(self, data: dict[str, Any], detailed: bool = False) -> str:
        chunks = data["chunks"][:4 if detailed else 2]
        lines = []
        if data.get("demo"):
            lines.append("⚠ ДЕМО: ниже синтетический учебный текст, не реальный ремонтный норматив.")
        for chunk in chunks:
            steps = self.extract_steps(chunk["excerpt"])
            lines.append(f"Проверка по разделу «{chunk['section']}»:")
            if steps:
                lines.extend(steps if detailed else steps[:4])
            else:
                lines.append(chunk["excerpt"][:700])
            lines.append(f"Источник: {chunk['manual']}, PDF стр. {chunk['pdf_page']}.")
        lines.append("Ограничение: окончательный диагноз и выпуск в рейс определяет специалист после осмотра.")
        return "\n".join(lines)

    @staticmethod
    def _result(reply, cards, events):
        return {"reply": reply, "cards": cards, "tool_events": events, "planner": "local-demo"}

    def _error(self, result, cards, events):
        return self._result(result["error"]["message"], cards, events)
