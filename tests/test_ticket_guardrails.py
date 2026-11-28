import asyncio

import pytest

from app.agent.local import LocalAgent
from app.domain import MLDiagnosis, ToolError
from app.tools.manager import ToolManager


class FakeML:
    code = "F09"
    title = "Турбо"
    confidence = 0.93
    quality = "good"

    async def diagnose(self, vehicle_id, session_id):
        failed = session_id == "S-03-01"
        return MLDiagnosis(
            vehicle_id=vehicle_id, session_id=session_id,
            status="check_failed" if failed else "anomaly",
            anomaly_type=None if failed else self.code,
            anomaly_title=None if failed else self.title,
            anomaly_score=None if failed else 0.88,
            confidence=None if failed else self.confidence,
            signal_quality="bad" if failed else self.quality,
            description="fake", model_version="fake",
        )


class FakeToir:
    def __init__(self):
        self.calls = []

    async def create_ticket(self, payload):
        self.calls.append(payload)
        return {"ticket_id": f"TKT-{len(self.calls):04d}", "status": "created"}


def manager(settings, vehicles, storage, retriever, ml=None):
    return ToolManager(settings, vehicles, storage, retriever, ml or FakeML(), FakeToir())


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


def test_warning_ticket_requires_explicit_ack_and_urgency_override(settings, vehicles, storage, retriever):
    class WarningML(FakeML):
        confidence = 0.66
        quality = "warning"

    async def scenario():
        tools = manager(settings, vehicles, storage, retriever, WarningML())
        agent = LocalAgent(tools)
        result = await agent.handle("warn", "А002АА777", "S-02-01", "Оформи заявку")
        draft = next(c["data"] for c in result["cards"] if c["kind"] == "draft")
        assert draft["requires_warning_ack"]
        with pytest.raises(ToolError) as error:
            tools.confirm_ticket(draft["draft_id"])
        assert error.value.code == "WARNING_ACK_REQUIRED"
        tools.confirm_ticket(draft["draft_id"], urgency="high", warning_acknowledged=True)
        ticket = await tools.submit_ticket(draft["draft_id"])
        assert ticket["ticket_id"] == "TKT-0001"
        assert tools.toir.calls[-1].urgency == "high"
    asyncio.run(scenario())


def test_engine_fault_mismatch_blocks_draft(settings, vehicles, storage, retriever):
    class MismatchML(FakeML):
        code = "F08"
        title = "Дизельная топливоподача"
        confidence = 0.86

    async def scenario():
        tools = manager(settings, vehicles, storage, retriever, MismatchML())
        agent = LocalAgent(tools)
        result = await agent.handle("mismatch", "А026АА777", "S-26-01", "Оформи заявку")
        assert not any(c["kind"] == "draft" for c in result["cards"])
        assert "не подходит двигателю" in result["reply"]
    asyncio.run(scenario())


class TimingML(FakeML):
    code = "F08"
    title = "Дизельная топливоподача"
    confidence = 0.86


def test_local_planning_mode_builds_source_ordered_plan(settings, vehicles, storage, retriever):
    async def scenario():
        tools = manager(settings, vehicles, storage, retriever)
        agent = LocalAgent(tools)
        result = await agent.handle(
            "plan", "А002АА777", "S-02-01",
            "турбокомпрессор наддув осмотр смазка", detail_mode="planning",
        )
        assert "## План ремонта по подтверждённому руководству" in result["reply"]
        assert "### Этап 1." in result["reply"]
        assert "### Детали и материалы" in result["reply"]
        assert "### Контроль результата" in result["reply"]
        assert "Источник этапа:" in result["reply"]
        assert "не указаны" in result["reply"]
        assert result["reply"].rstrip().splitlines()[-1].startswith("**Источники:**")
        assert not any(card["kind"] == "draft" for card in result["cards"])
    asyncio.run(scenario())


def test_local_detail_mode_changes_depth_of_manual_answer(settings, vehicles, storage, retriever):
    tools = manager(settings, vehicles, storage, retriever)
    agent = LocalAgent(tools)
    chunks = retriever.search("ЯМЗ-236М2", "турбокомпрессор наддув осмотр смазка", 4)
    data = {"chunks": chunks, "demo": True}

    brief = agent.manual_answer(data, detailed=False)
    detailed = agent.manual_answer(data, detailed=True)

    assert detailed.count("Источник:") > brief.count("Источник:")
    assert len(detailed) > len(brief)
    assert detailed.rstrip().splitlines()[-1].startswith("**Источники:**")


def test_f08_adjustment_requires_saved_mismatched_marks(settings, vehicles, storage, retriever):
    async def scenario():
        tools = manager(settings, vehicles, storage, retriever, TimingML())
        agent = LocalAgent(tools)
        blocked = await agent.handle("timing", "А002АА777", "S-02-01", "Оформи заявку")
        assert not any(c["kind"] == "draft" for c in blocked["cards"])
        assert "зафиксируйте результат сверки меток" in blocked["reply"]

        inspected = await agent.handle("timing", "А002АА777", "S-02-01", "Метки не совпали")
        inspection = next(c["data"] for c in inspected["cards"] if c["kind"] == "inspection")
        assert inspection["result"] == "mismatch"

        result = await agent.handle("timing", "А002АА777", "S-02-01", "Оформи заявку")
        draft = next(c["data"] for c in result["cards"] if c["kind"] == "draft")
        assert draft["inspection"]["inspection_id"] == inspection["inspection_id"]
        persisted = storage.get_draft(draft["draft_id"])
        assert persisted["inspection"]["result"] == "mismatch"
        tools.confirm_ticket(draft["draft_id"])
        ticket = await tools.submit_ticket(draft["draft_id"])
        assert ticket["ticket_id"] == "TKT-0001"
    asyncio.run(scenario())


def test_fleet_counts_separate_emergency_from_unrated(
    settings, vehicles, storage, retriever,
):
    async def scenario():
        tools = manager(settings, vehicles, storage, retriever)
        data = await tools.fleet_summary()
        assert {"normal", "attention", "quarantine", "unrated", "in_repair"} <= data["counts"].keys()
        assert sum(data["counts"][key] for key in (
            "normal", "attention", "quarantine", "unrated",
        )) == 50
        assert {row["fleet_state"] for row in data["vehicles"]} <= {
            "normal", "attention", "quarantine", "unrated",
        }
    asyncio.run(scenario())


def test_f08_matching_marks_block_adjustment_and_leave_cause_open(
    settings, vehicles, storage, retriever,
):
    async def scenario():
        tools = manager(settings, vehicles, storage, retriever, TimingML())
        agent = LocalAgent(tools)
        inspected = await agent.handle("timing-match", "А002АА777", "S-02-01", "Метки совпали")
        assert "причина F08 остаётся открытой" in inspected["reply"]

        result = await agent.handle("timing-match", "А002АА777", "S-02-01", "Оформи заявку")
        assert not any(c["kind"] == "draft" for c in result["cards"])
        assert "Регулировка не назначается" in result["reply"]
        saved = storage.latest_inspection(
            "А002АА777", "S-02-01", "F08_EARLY_INJECTION_TIMING",
        )
        assert saved["result"] == "match"
    asyncio.run(scenario())
