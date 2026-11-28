from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "demo"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    public_base_url: str = "http://localhost:8000"

    ml_api_base_url: str = "http://127.0.0.1:8101"
    toir_api_base_url: str = "http://127.0.0.1:8102"

    agent_mode: str = "local"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4.1-mini"
    llm_timeout_seconds: float = 30.0
    stt_model: str = ""
    stt_timeout_seconds: float = 60.0

    data_dir: Path = Path("data/demo")
    kb_path: Path = Path("private_kb")
    index_path: Path = Path("var/index")
    database_path: Path = Path("var/app.db")
    allow_demo_kb: bool = True
    embedding_model: str = "intfloat/multilingual-e5-small"
    reranker_model: str = ""

    confidence_confident_min: float = 0.70
    confidence_hypothesis_min: float = 0.50
    ticket_confidence_min: float = 0.50
    rag_top_k: int = 4
    rag_min_score: float = 0.12
    rag_min_coverage: float = 0.34
    public_quote_max_chars: int = 300
    max_llm_calls_per_action: int = 8
    max_tool_calls_per_action: int = 16
    draft_ttl_minutes: int = 15


@lru_cache
def get_settings() -> Settings:
    return Settings()
