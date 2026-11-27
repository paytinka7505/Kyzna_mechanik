from pathlib import Path

import pytest

from app.config import Settings
from app.rag.retriever import ManualRetriever
from app.storage import Storage
from app.tools.manager import ToolManager
from app.vehicle_store import VehicleStore
from scripts.generate_demo_data import main as generate_data
from scripts.generate_demo_kb import main as generate_kb


@pytest.fixture(scope="session")
def demo_root(tmp_path_factory):
    root = tmp_path_factory.mktemp("demo")
    generate_data(root / "data/demo")
    generate_kb(root / "data/demo_kb/chunks.jsonl")
    return root


@pytest.fixture
def settings(tmp_path, demo_root):
    return Settings(
        data_dir=demo_root / "data/demo", database_path=tmp_path / "test.db",
        index_path=demo_root / "data/demo_kb", allow_demo_kb=True,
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
