import asyncio

import pytest

from app.agent.local import LocalAgent
from app.domain import MLDiagnosis, ToolError
from app.tools.manager import ToolManager


class FakeML:
    async def diagnose(self, vehicle_id, session_id):
        failed = session_id == "S-03-01"
        return MLDiagnosis(
            vehicle_id=vehicle_id, session_id=session_id,
            status="check_failed" if failed else "anomaly",
            anomaly_type=None if failed else "F09", anomaly_title=None if failed else "Турбо",
            anomaly_score=None if failed else 0.88, confidence=None if failed else 0.93,
            signal_quality="bad" if failed else "good", description="fake", model_version="fake",
        )


class FakeToir:
    def __init__(self):
        self.calls = []

    async def create_ticket(self, payload):
        self.calls.append(payload)
        return {"ticket_id": f"TKT-{len(self.calls):04d}", "status": "created"}


def manager(settings, vehicles, storage, retriever):
    return ToolManager(settings, vehicles, storage, retriever, FakeML(), FakeToir())


def test_c1_draft_requires_confirmation_and_is_idempotent(settings, vehicles, storage, retriever):
    async def scenario():
        tools = manager(settings, vehicles, storage, retriever)
        agent = LocalAgent(tools)
        result = await agent.handle("c1", "А002АА777", "S-02-01", "Оформи заявку")
        draft = next(c["data"] for c in result["cards"] if c["kind"] == "draft")
        with pytest.raises(ToolError) as error:
            await tools.submit_ticket(draft["draft_id"])
        assert error.value.code == "CONFIRMATION_REQUIRED"
        tools.confirm_ticket(draft["draft_id"])
        first = await tools.submit_ticket(draft["draft_id"])
        second = await tools.submit_ticket(draft["draft_id"])
        assert first["ticket_id"] == second["ticket_id"] == "TKT-0001"
        assert len(tools.toir.calls) == 1
    asyncio.run(scenario())


def test_c3_cannot_draft(settings, vehicles, storage, retriever):
    async def scenario():
        tools = manager(settings, vehicles, storage, retriever)
        agent = LocalAgent(tools)
        result = await agent.handle("c3", "А003АА777", "S-03-01", "Оформи заявку")
        assert not any(c["kind"] == "draft" for c in result["cards"])
        assert "запрещена" in result["reply"]
    asyncio.run(scenario())
