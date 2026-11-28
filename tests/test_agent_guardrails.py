import asyncio
import json

from app.agent.loop import AgentOrchestrator
from app.tools.manager import ToolManager


class FakeResponse:
    status_code = 200

    def __init__(self, content):
        self.content = content

    def json(self):
        return {"choices": [{"message": {"role": "assistant", "content": self.content}}]}


class FakeAsyncClient:
    content = ""
    last_payload = None

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def post(self, *args, **kwargs):
        type(self).last_payload = kwargs["json"]
        return FakeResponse(self.content)


def test_llm_technical_reply_without_search_is_hidden(
    monkeypatch, settings, vehicles, storage, retriever,
):
    settings.agent_mode = "llm"
    settings.llm_api_key = "test-key"
    monkeypatch.setattr(FakeAsyncClient, "content", "Неподтверждённый технический совет")
    monkeypatch.setattr("app.agent.loop.httpx.AsyncClient", FakeAsyncClient)
    agent = AgentOrchestrator(settings, ToolManager(settings, vehicles, storage, retriever))

    async def scenario():
        return await agent.handle("no-evidence", "А002АА777", "S-02-01", "Какой момент затяжки?")

    result = asyncio.run(scenario())
    assert "Неподтверждённый технический совет" not in result["reply"]
    assert "технический ответ модели не показан" in result["reply"]
    assert result["tool_events"] == []


def test_llm_greeting_does_not_require_manual(
    monkeypatch, settings, vehicles, storage, retriever,
):
    settings.agent_mode = "llm"
    settings.llm_api_key = "test-key"
    monkeypatch.setattr(FakeAsyncClient, "content", "Здравствуйте! Чем помочь?")
    monkeypatch.setattr("app.agent.loop.httpx.AsyncClient", FakeAsyncClient)
    agent = AgentOrchestrator(settings, ToolManager(settings, vehicles, storage, retriever))

    async def scenario():
        return await agent.handle("greeting", None, None, "Привет")

    result = asyncio.run(scenario())
    assert result["reply"] == "Здравствуйте! Чем помочь?"


def test_final_source_section_is_guaranteed_without_duplicates():
    evidence = [{"manual": "Руководство ЯМЗ", "pdf_page": 31, "chunk_id": "one"}]
    plain = AgentOrchestrator._ensure_sources("Рекомендация", evidence, "ru")
    assert plain.startswith("Рекомендация")
    assert plain.rstrip().endswith("Источники: Руководство ЯМЗ, PDF стр. 31")

    with_sources = "Рекомендация\n\n**Источники:** Руководство ЯМЗ, PDF стр. 31"
    assert AgentOrchestrator._ensure_sources(with_sources, evidence, "ru") == with_sources
    assert AgentOrchestrator._ensure_sources(with_sources, evidence, "ru").count("Источники") == 1

    two_sources = evidence + [{
        "manual": "Второе руководство", "pdf_page": 32, "chunk_id": "two",
    }]
    incomplete = "Рекомендация\n\n**Источники:** Руководство ЯМЗ, PDF стр. 31"
    normalized = AgentOrchestrator._ensure_sources(incomplete, two_sources, "ru")
    assert normalized.count("Источники") == 1
    assert "Второе руководство, PDF стр. 32" in normalized


def test_citation_requires_exact_document_and_page_pair():
    evidence = [{"manual": "Правильное руководство", "pdf_page": 31, "chunk_id": "one"}]
    assert AgentOrchestrator._validate_citations(
        "Источник: Правильное руководство, PDF стр. 31", evidence,
    )
    assert not AgentOrchestrator._validate_citations(
        "Источник: Чужое руководство, PDF стр. 31", evidence,
    )
    assert AgentOrchestrator._validate_citations("PDF стр. 31", evidence)
    ambiguous = evidence + [{"manual": "Другое руководство", "pdf_page": 31, "chunk_id": "two"}]
    assert not AgentOrchestrator._validate_citations("PDF стр. 31", ambiguous)

    multiline = evidence + [{"manual": "Второе руководство", "pdf_page": 32, "chunk_id": "three"}]
    assert AgentOrchestrator._validate_citations(
        "Ответ.\n\n**Источники**\n"
        "- Правильное руководство, PDF стр. 31\n"
        "- Второе руководство, PDF стр. 32",
        multiline,
    )
    assert AgentOrchestrator._validate_citations(
        "Проверить зазор 0,20–0,40 мм — Правильное руководство, "
        "PDF стр. 31 — не путать с диапазоном страниц.",
        evidence,
    )
    table_pages = [
        {"manual": "Правильное руководство", "pdf_page": page, "chunk_id": str(page)}
        for page in (31, 33)
    ]
    assert AgentOrchestrator._validate_citations(
        "| Зазор | 0,25–0,30 мм (PDF стр. 31, 33) |\n"
        "**Источники**\n- Правильное руководство, PDF стр. 31\n"
        "- Правильное руководство, PDF стр. 33",
        table_pages,
    )
    assert AgentOrchestrator._validate_citations(
        "Source: Правильное руководство, PDF page 31", evidence,
    )
    assert AgentOrchestrator._validate_citations(
        "**Sources**\n- Правильное руководство, PDF p. 31", evidence,
    )
    assert AgentOrchestrator._validate_citations(
        "**Источник:** [Правильное руководство], PDF стр. 31.", evidence,
    )
    ranged = [{"manual": "236.01.01 РК", "pdf_page": page, "chunk_id": str(page)}
              for page in (257, 258)]
    assert AgentOrchestrator._validate_citations(
        "Источники: 236.01.01 РК, PDF стр. 257–258", ranged,
    )
    assert not AgentOrchestrator._validate_citations(
        "Источники: Чужое руководство, PDF стр. 257–258", ranged,
    )


class ToolCallResponse:
    status_code = 200

    def json(self):
        return {"choices": [{"message": {
            "role": "assistant", "content": None,
            "tool_calls": [{
                "id": "call-search", "type": "function",
                "function": {
                    "name": "search_manual",
                    "arguments": json.dumps({
                        "engine": "ЯМЗ-236М2",
                        "query": "турбокомпрессор наддув осмотр",
                        "top_k": 2,
                    }, ensure_ascii=False),
                },
            }],
        }}]}


class SearchLoopClient:
    payloads = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def post(self, *args, **kwargs):
        payload = kwargs["json"]
        type(self).payloads.append(payload)
        if "tools" in payload:
            return ToolCallResponse()
        return FakeResponse("Ответ без проверяемых ссылок.")


def test_search_loop_forces_final_answer_and_uses_evidence_fallback(
    monkeypatch, settings, vehicles, storage, retriever,
):
    settings.agent_mode = "llm"
    settings.llm_api_key = "test-key"
    settings.max_llm_calls_per_action = 4
    SearchLoopClient.payloads = []
    monkeypatch.setattr("app.agent.loop.httpx.AsyncClient", SearchLoopClient)
    agent = AgentOrchestrator(settings, ToolManager(settings, vehicles, storage, retriever))

    async def scenario():
        return await agent.handle(
            "search-loop", "А002АА777", "S-02-01",
            "Найди процедуру проверки турбокомпрессора", language="ru",
        )

    result = asyncio.run(scenario())
    assert len(SearchLoopClient.payloads) == 4
    assert "tools" in SearchLoopClient.payloads[-2]
    assert "tools" not in SearchLoopClient.payloads[-1]
    assert "Превышен безопасный лимит" not in result["reply"]
    assert "проверенные страницы" in result["reply"].lower()
    assert "Источники:" in result["reply"]
    assert "Проверка по разделу" not in result["reply"]
    assert "СОДЕРЖАНИЕ" not in result["reply"]
    assert sum(
        event["name"] == "search_manual" and event["ok"]
        for event in result["tool_events"]
    ) == 2


class DiagnosisCallResponse:
    status_code = 200

    def json(self):
        return {"choices": [{"message": {
            "role": "assistant", "content": None,
            "tool_calls": [{
                "id": "call-diagnosis", "type": "function",
                "function": {
                    "name": "run_diagnosis",
                    "arguments": json.dumps({
                        "vehicle_id": "А002АА777", "session_id": "S-02-01",
                    }, ensure_ascii=False),
                },
            }],
        }}]}


class DiagnosisOnceClient:
    payloads = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def post(self, *args, **kwargs):
        type(self).payloads.append(kwargs["json"])
        return DiagnosisCallResponse()


class NormalML:
    async def diagnose(self, vehicle_id, session_id):
        from app.domain import MLDiagnosis
        return MLDiagnosis(
            vehicle_id=vehicle_id, session_id=session_id, status="normal",
            anomaly_score=0.21, confidence=0.88, signal_quality="good",
            description="normal", model_version="test",
        )


def test_normal_diagnosis_blocks_repair_plan_and_release_instructions(
    monkeypatch, settings, vehicles, storage, retriever,
):
    settings.agent_mode = "llm"
    settings.llm_api_key = "test-key"
    monkeypatch.setattr("app.agent.loop.httpx.AsyncClient", DiagnosisOnceClient)
    tools = ToolManager(
        settings, vehicles, storage, retriever, ml_client=NormalML(),
    )
    agent = AgentOrchestrator(settings, tools)

    async def scenario():
        return await agent.handle(
            "normal", "А002АА777", "S-02-01",
            "Можно ли перегнать машину своим ходом?", language="ru",
        )

    result = asyncio.run(scenario())
    assert result["planner"] == "llm-normal-guard"
    assert result["tool_events"] == [{"name": "run_diagnosis", "ok": True}]
    assert "план ремонта не требуется" in result["reply"].lower()
    assert "прямого разрешения" in result["reply"].lower()
    assert "Этап 1" not in result["reply"]

    async def planning_scenario():
        return await agent.handle(
            "normal-plan", "А002АА777", "S-02-01",
            "Составь план ремонта", detail_mode="planning", language="ru",
        )

    planned = asyncio.run(planning_scenario())
    assert planned["planner"] == "llm-normal-guard"
    assert "план ремонта не составляется" in planned["reply"].lower()
    assert "Этап 1" not in planned["reply"]


def test_llm_receives_explicit_response_mode_instructions(
    monkeypatch, settings, vehicles, storage, retriever,
):
    settings.agent_mode = "llm"
    settings.llm_api_key = "test-key"
    monkeypatch.setattr(FakeAsyncClient, "content", "Hello")
    monkeypatch.setattr("app.agent.loop.httpx.AsyncClient", FakeAsyncClient)
    agent = AgentOrchestrator(settings, ToolManager(settings, vehicles, storage, retriever))

    async def ask(mode):
        return await agent.handle("mode", None, None, "Hello", detail_mode=mode, language="en")

    asyncio.run(ask("brief"))
    brief_context = FakeAsyncClient.last_payload["messages"][1]["content"]
    asyncio.run(ask("detailed"))
    detailed_context = FakeAsyncClient.last_payload["messages"][1]["content"]
    asyncio.run(ask("planning"))
    planning_context = FakeAsyncClient.last_payload["messages"][1]["content"]

    assert "Формат ответа: КРАТКО" in brief_context
    assert "top_k=2" in brief_context
    assert "Формат ответа: ПОДРОБНО" in detailed_context
    assert "top_k=4" in detailed_context
    assert "риск и условия применимости" in detailed_context
    assert "Формат ответа: ПЛАНИРОВАНИЕ РЕМОНТА" in planning_context
    assert "top_k=5" in planning_context
    assert "работы и замены в порядке зависимостей" in planning_context
    assert "Оформи итог таблицей" in planning_context
    assert "не создавай черновик или заявку" in planning_context.lower()


def test_llm_receives_selected_interface_language(
    monkeypatch, settings, vehicles, storage, retriever,
):
    settings.agent_mode = "llm"
    settings.llm_api_key = "test-key"
    monkeypatch.setattr(FakeAsyncClient, "content", "Hello! How can I help?")
    monkeypatch.setattr("app.agent.loop.httpx.AsyncClient", FakeAsyncClient)
    agent = AgentOrchestrator(settings, ToolManager(settings, vehicles, storage, retriever))

    async def scenario():
        return await agent.handle("english", None, None, "Hello", language="en")

    result = asyncio.run(scenario())
    context = FakeAsyncClient.last_payload["messages"][1]["content"]
    assert "English (en)" in context
    assert "обязательный язык всего ответа" in context
    assert result["reply"] == "Hello! How can I help?"
