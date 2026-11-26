from pathlib import Path

import pytest

from app.config import Settings
from app.rag.retriever import ManualRetriever
from app.storage import Storage
from app.tools.manager import ToolManager
from app.vehicle_store import VehicleStore


@pytest.fixture
def settings(tmp_path):
    return Settings(
        data_dir=Path("data/demo"), database_path=tmp_path / "test.db",
        index_path=tmp_path / "missing-index", allow_demo_kb=True,
        agent_mode="local",
    )


@pytest.fixture
def vehicles(settings):
    return VehicleStore(settings.data_dir)


@pytest.fixture
def storage(settings):
    return Storage(settings.database_path)


@pytest.fixture
def retriever(settings):
    return ManualRetriever(settings)
