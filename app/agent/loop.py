import json
import re
from typing import Any

import httpx

from app.agent.local import LocalAgent
from app.agent.prompts import SYSTEM_PROMPT
from app.config import Settings
from app.domain import ToolError
from app.tools.definitions import TOOLS
from app.tools.manager import ToolManager


class AgentOrchestrator:
    def __init__(self, settings: Settings, tools: ToolManager):
        self.settings = settings
        self.tools = tools
        self.local = LocalAgent(tools)

    async def handle(
        self, conversation_id: str, vehicle_id: str | None, session_id: str | None,
        message: str, detail_mode: str = "brief",
    ) -> dict[str, Any]:
        if self.settings.agent_mode == "local":
            return await self.local.handle(
                conversation_id, vehicle_id, session_id, message, detail_mode
            )
        if not self.settings.llm_api_key or self.settings.llm_api_key == "replace_me":
            return {
                "reply": "LLM_API_KEY не настроен. Для локальной демонстрации используйте AGENT_MODE=local.",
                "cards": [], "tool_events": [], "planner": "llm-error",
            }
        return await self._llm_loop(conversation_id, vehicle_id, session_id, message, detail_mode)

    async def _llm_loop(self, conversation_id, vehicle_id, session_id, message, detail_mode):
        context = (
            f"Серверный контекст: vehicle_id={vehicle_id}, session_id={session_id}. "
            "Если engine нужен инструменту, сначала получи карточку ТС. Режим ответа: " + detail_mode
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
                    "reply": f"LLM временно недоступна: {exc}. Повторите запрос; заявка не отправлялась.",
                    "cards": cards, "tool_events": events, "planner": "llm-error",
                }
            messages.append(assistant)
            calls = assistant.get("tool_calls") or []
            if not calls:
                reply = assistant.get("content") or "Нет ответа модели."
                if hard_safe_reply:
                    reply = hard_safe_reply
                elif not evidence and not self._allows_reply_without_manual(message, events):
                    reply = (
                        "Подтверждённый фрагмент руководства не получен, поэтому технический "
                        "ответ модели не показан. Уточните вопрос для повторного поиска или "
                        "выполните дефектовку. Нормативы другого двигателя не применяются."
                    )
                elif evidence:
                    valid = self._validate_citations(reply, evidence)
                    if not valid:
                        reply = (
                            "Ответ модели не прошёл проверку ссылок, поэтому не показан. "
                            "Повторите вопрос или используйте найденные источники:\n" + self._sources(evidence)
                        )
                    else:
                        try:
                            self.tools.retriever.verify_operations(
                                conversation_id, [c["chunk_id"] for c in evidence], [reply]
                            )
                        except ToolError:
                            reply = (
                                "В ответе обнаружено неподтверждённое число. Текст скрыт. "
                                "Проверенные источники:\n" + self._sources(evidence)
                            )
                        else:
                            reply += "\n\n" + self._sources(evidence)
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
                            hard_safe_reply = LocalAgent.diagnosis_text(result["data"])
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
            "reply": "Превышен безопасный лимит шагов агента. Уточните команду; автоматическая отправка заявки не выполнялась.",
            "cards": cards, "tool_events": events, "planner": "llm-limited",
        }

    @staticmethod
    def _allows_reply_without_manual(message: str, events: list[dict]) -> bool:
        service_messages = {
            "привет", "здравствуйте", "добрый день", "спасибо", "благодарю",
            "помощь", "help", "что ты умеешь", "кто ты",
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
            r"(?P<manual>[^;\n]+?),\s*PDF\s+стр\.?\s*(?P<page>\d+)",
            reply, flags=re.IGNORECASE,
        ))
        all_pages = re.findall(r"PDF\s+стр\.?\s*(\d+)", reply, flags=re.IGNORECASE)
        if len(citations) != len(all_pages):
            return False
        allowed = {(str(c["manual"]).strip(), str(c["pdf_page"])) for c in evidence}
        found = False
        for citation in citations:
            found = True
            manual = citation.group("manual").strip()
            manual = re.sub(
                r"^(?:источник(?:ы)?|документ)\s*:\s*", "", manual,
                flags=re.IGNORECASE,
            ).strip()
            if (manual, citation.group("page")) not in allowed:
                return False
        return found

    @staticmethod
    def _sources(evidence: list[dict]) -> str:
        unique = {(c["manual"], c["pdf_page"]) for c in evidence}
        return "Источники: " + "; ".join(f"{m}, PDF стр. {p}" for m, p in sorted(unique))
