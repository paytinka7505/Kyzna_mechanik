import re
from typing import Any

from app.rag.fault_queries import FAULT_UNIT_TERMS, procedure_query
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

        if "истори" in text or "раньше" in text:
            if not vehicle_id:
                return self._result("Сначала выберите ТС.", cards, events)
            result = await call("get_vehicle_history", {"vehicle_id": vehicle_id})
            if not result["ok"]:
                return self._error(result, cards, events)
            cards.append({"kind": "history", "data": result["data"]})
            return self._result("История проверок и созданных заявок показана ниже.", cards, events)

        if "метк" in text and any(word in text for word in ("совп", "сошл", "разошл")):
            if not vehicle_id or not session_id:
                return self._result("Выберите ТС и проверку перед фиксацией осмотра.", cards, events)
            mismatch = any(word in text for word in ("не совп", "не сошл", "разошл"))
            result = await call("record_inspection", {
                "vehicle_id": vehicle_id, "session_id": session_id,
                "hypothesis": "F08_EARLY_INJECTION_TIMING",
                "result": "mismatch" if mismatch else "match",
            })
            if not result["ok"]:
                return self._error(result, cards, events)
            inspection = result["data"]
            cards.append({"kind": "inspection", "data": inspection})
            return self._result(
                f"Осмотр сохранён: {inspection['result_label']}. "
                f"{inspection['next_action']}", cards, events,
            )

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
                query = procedure_query(diagnosis["engine_model"], code)
                found = await call("search_manual", {
                    "engine": diagnosis["engine_model"], "query": query,
                    "top_k": 5 if detail_mode == "planning" else 2,
                })
                if found["ok"]:
                    if detail_mode == "planning":
                        reply += "\n\n" + self.planning_answer(found["data"])
                    else:
                        reply += "\n\n" + self.manual_answer(
                            found["data"], detailed=detail_mode == "detailed"
                        )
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
            if diagnosis["decision"].get("requires_warning_ack"):
                reply_warning = (
                    "\n\nВнимание: запись с предупреждением. Черновик можно создать, "
                    "но отправка потребует отдельного подтверждения механика."
                )
            else:
                reply_warning = ""
            code = diagnosis["ml"]["anomaly_type"]
            query = procedure_query(diagnosis["engine_model"], code)
            found = await call("search_manual", {
                "engine": diagnosis["engine_model"], "query": query, "top_k": 4,
            })
            if not found["ok"]:
                return self._result(
                    "В руководстве этого двигателя не найдено подходящей процедуры. "
                    "Рекомендую дефектовку, но заявку без проверенной ссылки не отправляю.",
                    cards, events,
                )
            chunk = None
            operations = []
            candidates = sorted(
                found["data"]["chunks"],
                key=lambda item: item.get("source_kind") != "verified_procedure",
            )
            unit_term = FAULT_UNIT_TERMS.get(code, "")
            for candidate in candidates:
                if candidate.get("needs_visual_verification"):
                    continue
                if not self.tools.retriever.is_procedure_chunk(candidate):
                    continue
                if unit_term and unit_term not in candidate["excerpt"].lower():
                    continue
                candidate_steps = self.extract_steps(candidate["excerpt"])
                if len(candidate_steps) < 2:
                    candidate_steps = self.extract_operations(candidate["excerpt"])
                if code == "F08":
                    timing_steps = self.extract_timing_operations(candidate["excerpt"])
                    if timing_steps:
                        candidate_steps = timing_steps
                if candidate_steps:
                    chunk = candidate
                    operations = candidate_steps
                    break
            if not chunk or not operations:
                return self._result("Не удалось подтвердить операции проверенным текстовым источником. Заявка не создана.", cards, events)
            draft = await call("draft_ticket", {
                "vehicle_id": vehicle_id, "session_id": session_id,
                "conclusion": (
                    f"Вероятное отклонение: {diagnosis['ml']['anomaly_title']}. "
                    "Требуется ремонт/обслуживание по указанному источнику; "
                    "отклонение не считается окончательно подтверждённым."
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
                "Проект заявки на ремонт готов. Проверьте состав и нажмите «Подтвердить и отправить»."
                + reply_warning,
                cards, events,
            )

        if not vehicle_id:
            return self._result("Сначала выберите ТС: ответ ищется только по его двигателю.", cards, events)
        vehicle = self.tools.vehicles.get(vehicle_id)
        query = message
        if "перегн" in text or "своим ходом" in text:
            query = "ограничения эксплуатации перегон своим ходом безопасность повреждение"
        found = await call("search_manual", {
            "engine": vehicle["engine_model"], "query": query,
            "top_k": 5 if detail_mode == "planning" else 4,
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
        answer = (
            self.planning_answer(found["data"])
            if detail_mode == "planning"
            else self.manual_answer(found["data"], detailed=detail_mode == "detailed")
        )
        return self._result(prefix + answer, cards, events)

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
        if state == "MODEL_DATA_MISMATCH":
            details = data["decision"].get("engine_fault_mismatch") or {}
            message = details.get("message") or (
                "Тип неисправности не подходит двигателю этой машины; это ошибка модели."
            )
            return (
                f"{message} Диагноз по этому типу не ставится, нормативы другого двигателя "
                "не применяются. Повторите проверку или проведите дефектовку; заявка не создаётся."
            )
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
        warning = ""
        if state == "WARNING_ANOMALY":
            warning = (
                " Внимание: запись с предупреждением; заявка возможна только после "
                "явного подтверждения механика."
            )
        return (
            f"Наблюдения: есть акустические признаки вероятного отклонения «{ml['anomaly_title']}» "
            f"({ml['anomaly_type']}), score={ml['anomaly_score']:.2f}, confidence={ml['confidence']:.2f}.\n"
            "Это не окончательный диагноз: требуется проверка на автомобиле." + warning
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

    @staticmethod
    def safe_quote(text: str, limit: int) -> str:
        """Clip only at a complete line/sentence boundary, never in the middle of a normative value."""
        selected = []
        used = 0
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if used + len(line) + 1 > limit:
                break
            selected.append(line)
            used += len(line) + 1
        if selected:
            return "\n".join(selected)
        for sentence in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text)):
            candidate = sentence.strip()
            if candidate and len(candidate) <= limit:
                return candidate
        return ""

    @staticmethod
    def extract_timing_operations(text: str) -> list[str]:
        """Keep the exact F08 timing actions instead of unrelated pump-install steps."""
        timing_terms = ("метк", "опережен", "впрыск", "муфт")
        action_terms = (
            "совмест", "отрегулир", "регулир", "установ", "затян",
            "ослабить", "провернуть", "проворач",
        )
        operations = []
        cleaned = re.sub(r"\s+", " ", text)
        for sentence in re.split(r"(?<=[.!?;])\s+", cleaned):
            candidate = sentence.strip(" \n\r\t-–—;")
            lower = candidate.lower()
            if len(candidate) < 25 or len(candidate) > 900:
                continue
            if any(term in lower for term in timing_terms) and any(
                term in lower for term in action_terms
            ):
                operations.append(candidate)
        direct_timing = [
            operation for operation in operations
            if any(term in operation.lower() for term in ("метк", "опережен", "впрыск"))
        ]
        return (direct_timing or operations)[:4]

    @staticmethod
    def extract_operations(text: str) -> list[str]:
        """Extract literal action sentences from manuals that use prose instead of numbered steps."""
        cleaned = re.sub(r"\s+", " ", text).strip()
        sentences = re.split(r"(?<=[.!?])\s+", cleaned)
        markers = (
            "проверить", "осмотреть", "очистить", "промыть", "защитить", "отсоедин",
            "придерживать", "убедиться", "выполнить", "заменить", "отрегулировать",
            "долить", "подключить", "вынуть", "снять", "установить", "зафиксировать",
        )
        operations = []
        for sentence in sentences:
            candidate = sentence.strip(" \n\r\t-–—")
            lower = candidate.lower()
            if len(candidate) < 25 or len(candidate) > 500:
                continue
            if any(marker in lower for marker in markers):
                operations.append(candidate)
            if len(operations) >= 4:
                break
        return operations

    def manual_answer(self, data: dict[str, Any], detailed: bool = False) -> str:
        requested = data["chunks"][:4 if detailed else 2]
        chunks = []
        seen_pages = set()
        for chunk in requested:
            identity = (chunk["manual"], chunk["pdf_page"])
            if identity in seen_pages and not chunk.get("continuation"):
                continue
            seen_pages.add(identity)
            chunks.append(chunk)
        lines = []
        if data.get("demo"):
            lines.append("⚠ ДЕМО: ниже синтетический учебный текст, не реальный ремонтный норматив.")
        for chunk in chunks:
            lines.append(f"Проверка по разделу «{chunk['section']}»:")
            if chunk.get("source_kind") == "verified_procedure":
                # A reviewed figure/procedure must stay intact instead of being parsed as a numbered list.
                lines.append(chunk["excerpt"])
            else:
                steps = self.extract_steps(chunk["excerpt"])
                if steps:
                    lines.extend(steps if detailed else steps[:4])
                else:
                    quote_limit = self.tools.settings.public_quote_max_chars if self.tools else 300
                    quote = self.safe_quote(chunk["excerpt"], quote_limit)
                    if quote:
                        lines.append(quote)
            if chunk.get("needs_visual_verification"):
                lines.append("⚠ OCR этой страницы ещё требует визуальной сверки с PDF.")
            lines.append(f"Источник: {chunk['manual']}, PDF стр. {chunk['pdf_page']}.")
        lines.append("Ограничение: окончательный диагноз и выпуск в рейс определяет специалист после осмотра.")
        lines.append(self.source_summary(chunks))
        return "\n".join(lines)

    @staticmethod
    def source_summary(chunks: list[dict[str, Any]]) -> str:
        unique = {(chunk["manual"], chunk["pdf_page"]) for chunk in chunks}
        sources = "; ".join(
            f"{manual}, PDF стр. {page}" for manual, page in sorted(unique)
        )
        return f"**Источники:** {sources}"

    def planning_answer(self, data: dict[str, Any]) -> str:
        """Build an honest, source-ordered plan without inventing parts or dependencies."""
        requested = data["chunks"][:4]
        chunks = []
        seen = set()
        for chunk in requested:
            identity = (chunk["manual"], chunk["pdf_page"])
            if identity in seen and not chunk.get("continuation"):
                continue
            seen.add(identity)
            chunks.append(chunk)

        lines = [
            "## План ремонта по подтверждённому руководству",
            "Это предварительная последовательность, а не окончательное назначение замен.",
        ]
        if data.get("demo"):
            lines.append(
                "⚠ ДЕМО: план построен по синтетическому учебному тексту, "
                "а не по реальному ремонтному нормативу."
            )
        if any(chunk.get("needs_visual_verification") for chunk in chunks):
            lines.append(
                "⚠ Часть страниц требует визуальной сверки с PDF. "
                "До сверки не заказывайте детали и не создавайте заявку."
            )

        replacement_steps = []
        for number, chunk in enumerate(chunks, start=1):
            section = chunk["section"] or "Проверка узла"
            lines.append(f"### Этап {number}. {section}")
            steps = self.extract_steps(chunk["excerpt"])
            if not steps:
                steps = self.extract_operations(chunk["excerpt"])
            if not steps:
                quote = self.safe_quote(chunk["excerpt"], 800)
                steps = [quote] if quote else ["В найденном фрагменте нет пошагового описания."]
            lines.extend(f"- {step}" for step in steps)
            replacement_steps.extend(
                step for step in steps
                if any(marker in step.lower() for marker in ("замен", "установ", "отрегулир"))
            )
            lines.append(f"Источник этапа: {chunk['manual']}, PDF стр. {chunk['pdf_page']}.")

        lines.append("### Детали и материалы")
        if replacement_steps:
            lines.append(
                "Работы с заменой или регулировкой приведены выше в порядке руководства. "
                "Не переносите их в заявку без проверки фактического состояния узла."
            )
        else:
            lines.append(
                "Явная замена детали в подтверждённом фрагменте не указана. "
                "Сначала выполните проверку и дефектовку."
            )
        lines.append(
            "Точный перечень деталей, количество, артикулы и совместимость в подтверждённом "
            "фрагменте не указаны. Подбирать и заказывать их без дефектовки нельзя."
        )
        lines.append("### Контроль результата")
        lines.append(
            "После работ повторно проверьте узел и запишите результат осмотра. "
            "Решение о выпуске автомобиля принимает механик или ОТК."
        )
        lines.append(
            "Ограничение: местоположение деталей, момент затяжки и порядок операций "
            "применяются только по указанным страницам руководства этого двигателя."
        )
        lines.append(self.source_summary(chunks))
        return "\n".join(lines)

    @staticmethod
    def _result(reply, cards, events):
        return {"reply": reply, "cards": cards, "tool_events": events, "planner": "local-demo"}

    def _error(self, result, cards, events):
        return self._result(result["error"]["message"], cards, events)
