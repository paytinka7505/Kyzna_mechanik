import asyncio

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


def test_citation_requires_exact_document_and_page_pair():
    evidence = [{"manual": "Правильное руководство", "pdf_page": 31, "chunk_id": "one"}]
    assert AgentOrchestrator._validate_citations(
        "Источник: Правильное руководство, PDF стр. 31", evidence,
    )
    assert not AgentOrchestrator._validate_citations(
        "Источник: Чужое руководство, PDF стр. 31", evidence,
    )
    assert not AgentOrchestrator._validate_citations("PDF стр. 31", evidence)
    assert AgentOrchestrator._validate_citations(
        "Source: Правильное руководство, PDF page 31", evidence,
    )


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
