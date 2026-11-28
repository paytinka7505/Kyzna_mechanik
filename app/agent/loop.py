import json
import re
from typing import Any

import httpx

from app.agent.i18n import LANGUAGE_NAMES, message as localized_message, safe_diagnosis_text
from app.agent.local import LocalAgent
from app.agent.prompts import SYSTEM_PROMPT
from app.config import Settings
from app.domain import ToolError
from app.rag.fault_queries import procedure_query
from app.tools.definitions import TOOLS
from app.tools.manager import ToolManager


RESPONSE_MODE_GUIDANCE = {
    "brief": (
        "Формат ответа: КРАТКО. Начни с прямого ответа или вердикта. Затем дай не более "
        "четырёх ключевых шагов. При вопросе к руководству вызывай search_manual с top_k=2. "
        "Не повторяй вводные и не пересказывай полную процедуру. Обязательные предупреждения, "
        "ограничения безопасности и точные ссылки сохраняй."
    ),
    "detailed": (
        "Формат ответа: ПОДРОБНО. Сначала дай прямой ответ. Затем раскрой: что обнаружено; "
        "почему это важно; проверку или действия; риск и условия применимости; следующий шаг. "
        "При вопросе к руководству вызывай search_manual с top_k=4. Приводи полный применимый "
        "порядок действий и объясняй термины, но не добавляй сведений, которых нет в источнике. "
        "Для простой служебной команды не создавай искусственно длинный ответ."
    ),
    "planning": (
        "Формат ответа: ПЛАНИРОВАНИЕ РЕМОНТА. При выбранном ТС сначала вызови run_diagnosis, "
        "если диагноз текущего действия ещё не получен. Затем найди процедуру через search_manual "
        "с top_k=5; при необходимости сделай второй поиск с top_k=5 по деталям, крепежу или "
        "расходным материалам. Составь упорядоченный план этапами: подготовка и безопасность; "
        "проверка; работы и замены в порядке зависимостей; детали и материалы; контроль после "
        "ремонта. Оформи итог таблицей: №; работа или замена; необходимые детали; зависимость "
        "от предыдущего шага; источник и PDF-страница. Первый шаг должен быть выполнимым "
        "действием, а не догадкой о неисправности. Перечень деталей, количество и очерёдность "
        "замен приводи только если это прямо подтверждено фрагментом; "
        "иначе напиши «в подтверждённом фрагменте не указано» и предложи дефектовку. Не создавай "
        "черновик или заявку без отдельной команды механика. Если применимой процедуры нет, "
        "не придумывай план: честно объясни пробел и конкретное действие вне продукта."
    ),
}


class AgentOrchestrator:
    def __init__(self, settings: Settings, tools: ToolManager):
        self.settings = settings
        self.tools = tools
        self.local = LocalAgent(tools)

    async def handle(
        self, conversation_id: str, vehicle_id: str | None, session_id: str | None,
        message: str, detail_mode: str = "brief", language: str = "ru",
    ) -> dict[str, Any]:
        if self.settings.agent_mode == "local":
            return await self.local.handle(
                conversation_id, vehicle_id, session_id, message, detail_mode
            )
        if vehicle_id and session_id and (
            detail_mode == "planning" or self._is_release_question(message)
        ):
            try:
                diagnosis = await self.tools.run_diagnosis(vehicle_id, session_id)
            except ToolError:
                diagnosis = None
            if diagnosis and diagnosis["decision"]["state"] == "NORMAL":
                key = (
                    "normal_release"
                    if self._is_release_question(message)
                    else "normal_no_plan"
                )
                return {
                    "reply": localized_message(key, language),
                    "cards": [{"kind": "diagnosis", "data": diagnosis}],
                    "tool_events": [{"name": "run_diagnosis", "ok": True}],
                    "planner": "llm-normal-guard",
                }
        if not self.settings.llm_api_key or self.settings.llm_api_key == "replace_me":
            return {
                "reply": localized_message("llm_key_missing", language),
                "cards": [], "tool_events": [], "planner": "llm-error",
            }
        return await self._llm_loop(
            conversation_id, vehicle_id, session_id, message, detail_mode, language
        )

    async def prepare_draft(
        self, conversation_id: str, vehicle_id: str, session_id: str,
    ) -> dict[str, Any]:
        """Explicit ticket action: deterministic extraction, never free-form LLM JSON."""
        result = await self.local.handle(
            conversation_id, vehicle_id, session_id,
            "Оформи заявку на ремонт", "brief",
        )
        result["planner"] = "deterministic-draft"
        return result

    async def _llm_loop(
        self, conversation_id, vehicle_id, session_id, message, detail_mode, language="ru"
    ):
        response_mode = detail_mode if detail_mode in RESPONSE_MODE_GUIDANCE else "brief"
        context = (
            f"Серверный контекст: vehicle_id={vehicle_id}, session_id={session_id}. "
            "Если engine нужен инструменту, сначала получи карточку ТС. "
            f"{RESPONSE_MODE_GUIDANCE[response_mode]} "
            "Язык интерфейса и обязательный язык всего ответа: "
            f"{LANGUAGE_NAMES.get(language, LANGUAGE_NAMES['en'])} ({language}). "
            "Не используй внутренние коды решений. Формулируй query для search_manual "
            "по-русски, даже если ответ нужен на другом языке. Выполняй не более двух "
            "успешных вызовов search_manual на один ответ и после получения достаточных "
            "фрагментов сразу переходи к ответу."
        )
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "system", "content": context},
            {"role": "user", "content": message},
        ]
        cards = []
        events = []
        evidence = []
        hard_safe_reply = None
        normal_guard_reply = None
        manual_searches = 0
        search_budget_notice = False
        call_budget = self.settings.max_llm_calls_per_action
        for call_index in range(call_budget):
            server_search_notes = []
            force_final = bool(evidence) and call_index == call_budget - 1
            if force_final:
                messages.append({
                    "role": "system",
                    "content": (
                        "Лимит поиска исчерпан. Ответь сейчас без вызова инструментов, "
                        "используя только уже полученные фрагменты. Разрешены только эти "
                        f"ссылки: {self._sources(evidence, language)}"
                    ),
                })
            payload = {
                "model": self.settings.llm_model, "messages": messages,
                "temperature": 0.1,
            }
            if not force_final:
                payload["tools"] = TOOLS
                payload["tool_choice"] = "auto"
            try:
                async with httpx.AsyncClient(timeout=self.settings.llm_timeout_seconds) as client:
                    response = await client.post(
                        f"{self.settings.llm_base_url.rstrip('/')}/chat/completions",
                        headers={"Authorization": f"Bearer {self.settings.llm_api_key}"},
                        json=payload,
                    )
                if response.status_code != 200:
                    raise ToolError("LLM_HTTP_ERROR", f"LLM API: HTTP {response.status_code}", True)
                data = response.json()
                assistant = data["choices"][0]["message"]
            except (httpx.HTTPError, KeyError, IndexError, ValueError, ToolError) as exc:
                return {
                    "reply": localized_message("llm_unavailable", language, error=exc),
                    "cards": cards, "tool_events": events, "planner": "llm-error",
                }
            messages.append(assistant)
            calls = assistant.get("tool_calls") or []
            if not calls:
                reply = assistant.get("content") or localized_message("no_answer", language)
                if hard_safe_reply:
                    reply = hard_safe_reply
                elif not evidence and not self._allows_reply_without_manual(message, events):
                    reply = localized_message("no_evidence", language)
                elif evidence:
                    valid = self._validate_citations(reply, evidence)
                    if not valid:
                        reply = self._evidence_fallback(evidence, response_mode, language)
                    else:
                        try:
                            self.tools.retriever.verify_operations(
                                conversation_id, [c["chunk_id"] for c in evidence], [reply]
                            )
                        except ToolError:
                            reply = self._evidence_fallback(evidence, response_mode, language)
                        else:
                            reply = self._ensure_sources(reply, evidence, language)
                return {"reply": reply, "cards": cards, "tool_events": events, "planner": "llm"}
            if len(events) + len(calls) > self.settings.max_tool_calls_per_action:
                break
            for call in calls:
                name = call["function"]["name"]
                try:
                    args = json.loads(call["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                if name == "search_manual" and manual_searches >= 2:
                    result = ToolError(
                        "SEARCH_BUDGET_EXHAUSTED",
                        "Лимит поиска исчерпан: не вызывай search_manual снова, "
                        "сформируй ответ по уже полученным подтверждённым фрагментам",
                    ).as_dict()
                else:
                    result = await self.tools.dispatch(name, args, conversation_id, vehicle_id)
                events.append({"name": name, "ok": result["ok"]})
                if result["ok"]:
                    if name == "run_diagnosis":
                        cards.append({"kind": "diagnosis", "data": result["data"]})
                        state = result["data"]["decision"]["state"]
                        if state in {
                            "RECORDING_FAILED", "DATA_INCONSISTENT", "MODEL_DATA_MISMATCH",
                            "UNCERTAIN", "INSUFFICIENT_CONFIDENCE",
                        }:
                            hard_safe_reply = safe_diagnosis_text(result["data"], language)
                        elif state == "NORMAL" and (
                            response_mode == "planning"
                            or self._is_release_question(message)
                        ):
                            key = (
                                "normal_release"
                                if self._is_release_question(message)
                                else "normal_no_plan"
                            )
                            normal_guard_reply = localized_message(key, language)
                            hard_safe_reply = normal_guard_reply
                        elif result["data"]["decision"].get("can_describe_defect"):
                            target_query = procedure_query(
                                result["data"]["engine_model"],
                                result["data"]["ml"]["anomaly_type"],
                            )
                            targeted = await self.tools.dispatch(
                                "search_manual",
                                {
                                    "engine": result["data"]["engine_model"],
                                    "query": target_query,
                                    "top_k": 3,
                                },
                                conversation_id, vehicle_id,
                            )
                            events.append({
                                "name": "search_manual",
                                "ok": targeted["ok"],
                                "source": "diagnosis",
                            })
                            if targeted["ok"]:
                                evidence.extend(targeted["data"]["chunks"])
                                server_search_notes.append(
                                    "Серверный поиск по коду диагноза уже нашёл:\n"
                                    + "\n".join(
                                        f"- {chunk['manual']}, PDF стр. "
                                        f"{chunk['pdf_page']}: {chunk['excerpt'][:500]}"
                                        for chunk in targeted["data"]["chunks"]
                                    )
                                )
                    elif name == "search_manual":
                        manual_searches += 1
                        evidence.extend(result["data"]["chunks"])
                    elif name == "record_inspection":
                        cards.append({"kind": "inspection", "data": result["data"]})
                    elif name == "draft_ticket":
                        cards.append({"kind": "draft", "data": result["data"]})
                    elif name == "submit_ticket":
                        cards.append({"kind": "ticket", "data": result["data"]})
                    elif name == "get_vehicle_history":
                        cards.append({"kind": "history", "data": result["data"]})
                    elif name == "fleet_summary":
                        cards.append({"kind": "fleet", "data": result["data"]})
                messages.append({
                    "role": "tool", "tool_call_id": call["id"],
                    "content": json.dumps(result, ensure_ascii=False),
                })
                if normal_guard_reply:
                    return {
                        "reply": normal_guard_reply,
                        "cards": cards, "tool_events": events,
                        "planner": "llm-normal-guard",
                    }
            for note in server_search_notes:
                messages.append({"role": "system", "content": note})
            if manual_searches >= 2 and not search_budget_notice:
                search_budget_notice = True
                messages.append({
                    "role": "system",
                    "content": (
                        "Получены два набора подтверждённых фрагментов. "
                        "Не вызывай search_manual снова; сформируй итоговый ответ. "
                        f"Разрешены только эти ссылки: {self._sources(evidence, language)}"
                    ),
                })
        if evidence:
            return {
                "reply": self._evidence_fallback(evidence, response_mode, language),
                "cards": cards, "tool_events": events, "planner": "llm-evidence-fallback",
            }
        return {
            "reply": hard_safe_reply or localized_message("limited", language),
            "cards": cards, "tool_events": events, "planner": "llm-limited",
        }

    def _evidence_fallback(
        self, evidence: list[dict], response_mode: str, language: str,
    ) -> str:
        return (
            localized_message("citation_fallback", language)
            + "\n\n"
            + self._sources(evidence, language)
        )

    @staticmethod
    def _is_release_question(message: str) -> bool:
        text = message.lower()
        return any(term in text for term in (
            "перегн", "своим ходом", "выпуск", "в рейс",
            "drive", "tow", "release", "चलाकर", "रवाना",
        ))

    @staticmethod
    def _allows_reply_without_manual(message: str, events: list[dict]) -> bool:
        service_messages = {
            "привет", "здравствуйте", "добрый день", "спасибо", "благодарю",
            "помощь", "help", "hello", "hi", "что ты умеешь", "кто ты",
            "नमस्ते", "धन्यवाद",
        }
        normalized = re.sub(r"[\s!?.]+", " ", message.lower()).strip()
        if normalized in service_messages:
            return True
        structured_tools = {
            "run_diagnosis", "record_inspection", "draft_ticket", "submit_ticket",
            "get_vehicle_history", "fleet_summary",
        }
        return any(event["ok"] and event["name"] in structured_tools for event in events)

    @staticmethod
    def _normalize_manual(value: str) -> str:
        value = value.lower().replace("ё", "е")
        value = re.sub(
            r"(?:источник(?:и)?|документ|sources?|स्रोत)\s*:?", " ", value,
            flags=re.IGNORECASE,
        )
        value = re.sub(r"[^\wа-я]+", " ", value, flags=re.IGNORECASE)
        return re.sub(r"\s+", " ", value).strip()

    @classmethod
    def _validate_citations(cls, reply: str, evidence: list[dict]) -> bool:
        explicit_pattern = re.compile(
            r"(?P<manual>[^\n;|]+?)\s*[,;|]\s*(?:PDF\s*)?"
            r"(?:стр\.?|страниц[аы]?|page|p\.|pp\.|पृष्ठ)\s*"
            r"(?P<start>\d+)(?:[ \t]*[-–][ \t]*(?P<end>\d+))?",
            flags=re.IGNORECASE,
        )
        page_pattern = re.compile(
            r"(?:PDF\s*)?(?:стр\.?|страниц[аы]?|page|p\.|pp\.|पृष्ठ)\s*"
            r"(?P<start>\d+)(?:[ \t]*[-–][ \t]*(?P<end>\d+))?",
            flags=re.IGNORECASE,
        )
        allowed_pairs = {
            (cls._normalize_manual(str(chunk["manual"])), int(chunk["pdf_page"]))
            for chunk in evidence
        }
        manuals_by_page: dict[int, set[str]] = {}
        for manual, page in allowed_pairs:
            manuals_by_page.setdefault(page, set()).add(manual)

        mentioned_pages = set()
        for page_match in page_pattern.finditer(reply):
            start = int(page_match.group("start"))
            end = int(page_match.group("end") or start)
            if end < start:
                return False
            mentioned_pages.update(range(start, end + 1))
        if not mentioned_pages or any(
            page not in manuals_by_page for page in mentioned_pages
        ):
            return False

        explicitly_covered = set()
        document_markers = re.compile(
            r"(?:\bрэ\b|\bрк\b|руководств|manual|handbook|पुस्तिका)", re.IGNORECASE
        )
        for citation in explicit_pattern.finditer(reply):
            manual = cls._normalize_manual(citation.group("manual"))
            named_pair = any(
                candidate_manual in f" {manual} "
                for candidate_manual, _ in allowed_pairs
            )
            if not named_pair:
                # A table cell like "(PDF стр. 31, 33)" is a page-only reference,
                # not a claim about a foreign manual. Named wrong manuals still fail.
                if document_markers.search(citation.group("manual")):
                    return False
                continue
            start = int(citation.group("start"))
            end = int(citation.group("end") or start)
            pages = set(range(start, end + 1)) if end >= start else set()
            if not pages:
                return False
            for page in pages:
                if not any(
                    candidate_manual in f" {manual} " and candidate_page == page
                    for candidate_manual, candidate_page in allowed_pairs
                ):
                    return False
                explicitly_covered.add(page)

        # A page-only reference is safe only when that page identifies exactly
        # one manual in the retrieved evidence. Ambiguous pages require a title.
        for page in mentioned_pages - explicitly_covered:
            if len(manuals_by_page[page]) != 1:
                return False
        return True

    @staticmethod
    def _sources(evidence: list[dict], language: str = "ru") -> str:
        unique = {(c["manual"], c["pdf_page"]) for c in evidence}
        labels = {
            "ru": ("Источники", "PDF стр."),
            "en": ("Sources", "PDF page"),
            "hi": ("स्रोत", "PDF पृष्ठ"),
        }
        title, page = labels.get(language, labels["en"])
        return title + ": " + "; ".join(f"{m}, {page} {p}" for m, p in sorted(unique))

    @classmethod
    def _ensure_sources(cls, reply: str, evidence: list[dict], language: str) -> str:
        """Guarantee a final source section without duplicating a model-created one."""
        expected = {(str(c["manual"]).lower(), str(c["pdf_page"])) for c in evidence}
        tail = reply.rstrip()[-1000:].lower()
        heading_pattern = re.compile(
            r"(?im)^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:источник|sources?|स्रोत)"
        )
        headings = list(heading_pattern.finditer(tail))

        def pair_present(manual: str, page: str) -> bool:
            return manual in tail and any(
                f"{label} {page}" in tail
                for label in ("стр.", "page", "p.", "पृष्ठ")
            )

        has_all_pairs = all(pair_present(manual, page) for manual, page in expected)
        if headings and has_all_pairs:
            return reply.rstrip()
        if headings:
            # Replace an incomplete model source section with one canonical block.
            cut = len(reply.rstrip()) - len(tail) + headings[-1].start()
            return reply[:cut].rstrip() + "\n\n" + cls._sources(evidence, language)
        return reply.rstrip() + "\n\n" + cls._sources(evidence, language)
