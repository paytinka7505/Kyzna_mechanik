import json
import re
from typing import Any

import httpx

from app.agent.i18n import LANGUAGE_NAMES, message as localized_message, safe_diagnosis_text
from app.agent.local import LocalAgent
from app.agent.prompts import SYSTEM_PROMPT
from app.config import Settings
from app.domain import ToolError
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
        if not self.settings.llm_api_key or self.settings.llm_api_key == "replace_me":
            return {
                "reply": localized_message("llm_key_missing", language),
                "cards": [], "tool_events": [], "planner": "llm-error",
            }
        return await self._llm_loop(
            conversation_id, vehicle_id, session_id, message, detail_mode, language
        )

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
            "Не используй внутренние коды решений."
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
        for _ in range(self.settings.max_llm_calls_per_action):
            payload = {
                "model": self.settings.llm_model, "messages": messages,
                "tools": TOOLS, "tool_choice": "auto", "temperature": 0.1,
            }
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
                        reply = localized_message("invalid_citations", language) + self._sources(evidence, language)
                    else:
                        try:
                            self.tools.retriever.verify_operations(
                                conversation_id, [c["chunk_id"] for c in evidence], [reply]
                            )
                        except ToolError:
                            reply = localized_message("unverified_number", language) + self._sources(evidence, language)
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
                    elif name == "search_manual":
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
        return {
            "reply": localized_message("limited", language),
            "cards": cards, "tool_events": events, "planner": "llm-limited",
        }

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
    def _validate_citations(reply: str, evidence: list[dict]) -> bool:
        citations = list(re.finditer(
            r"(?P<manual>[^;\n]+?),\s*PDF\s+(?:стр\.?|page|पृष्ठ)\s*(?P<page>\d+)",
            reply, flags=re.IGNORECASE,
        ))
        all_pages = re.findall(
            r"PDF\s+(?:стр\.?|page|पृष्ठ)\s*(\d+)", reply, flags=re.IGNORECASE
        )
        if len(citations) != len(all_pages):
            return False
        allowed = {(str(c["manual"]).strip(), str(c["pdf_page"])) for c in evidence}
        found = False
        for citation in citations:
            found = True
            manual = citation.group("manual").strip()
            manual = re.sub(
                r"^(?:источник(?:ы)?|документ|source|स्रोत)\s*:\s*", "", manual,
                flags=re.IGNORECASE,
            ).strip()
            if (manual, citation.group("page")) not in allowed:
                return False
        return found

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
        has_heading = bool(re.search(
            r"(?im)^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:источник|sources?|स्रोत)", tail
        ))
        def pair_present(manual: str, page: str) -> bool:
            return manual in tail and any(
                f"{label} {page}" in tail
                for label in ("стр.", "page", "पृष्ठ")
            )

        has_all_pairs = all(pair_present(manual, page) for manual, page in expected)
        if has_heading and has_all_pairs:
            return reply.rstrip()
        return reply.rstrip() + "\n\n" + cls._sources(evidence, language)
