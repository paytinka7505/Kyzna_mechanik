import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.agent.loop import AgentOrchestrator
from app.config import Settings, get_settings
from app.domain import ToolError
from app.integrations.clients import MLClient, ToirClient
from app.integrations.speech import SpeechToTextClient
from app.rag.retriever import ManualRetriever
from app.storage import Storage
from app.tools.manager import InspectionInput, ToolManager
from app.vehicle_store import VehicleStore


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = None
    vehicle_id: str | None = None
    session_id: str | None = None
    detail_mode: Literal["brief", "detailed", "planning"] = "brief"
    language: Literal["ru", "en", "hi"] = "ru"


class InspectionRequest(InspectionInput):
    conversation_id: str | None = None


class PrepareDraftRequest(BaseModel):
    vehicle_id: str
    session_id: str
    conversation_id: str | None = None


class StepRequest(BaseModel):
    step: int = Field(ge=1, le=100)
    done: bool


class ConfirmRequest(BaseModel):
    urgency: str | None = None
    warning_acknowledged: bool = False


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        vehicles = VehicleStore(settings.data_dir)
        storage = Storage(settings.database_path)
        retriever = ManualRetriever(settings)
        tools = ToolManager(
            settings, vehicles, storage, retriever,
            MLClient(settings.ml_api_base_url), ToirClient(settings.toir_api_base_url),
        )
        app.state.settings = settings
        app.state.vehicles = vehicles
        app.state.storage = storage
        app.state.retriever = retriever
        app.state.tools = tools
        app.state.agent = AgentOrchestrator(settings, tools)
        yield

    app = FastAPI(title="Цифровой механик", version="0.1.0", lifespan=lifespan)
    static = Path(__file__).parent / "static"
    app.mount("/static", StaticFiles(directory=static), name="static")

    @app.exception_handler(ToolError)
    async def tool_error_handler(_: Request, exc: ToolError):
        status = 404 if "NOT_FOUND" in exc.code else 409 if "BLOCKED" in exc.code or "REQUIRED" in exc.code else 422
        raise HTTPException(status, {"code": exc.code, "message": exc.message})

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(static / "index.html")

    @app.get("/healthz")
    def health():
        return {"status": "ok", "service": "digital-mechanic"}

    @app.get("/readyz")
    def ready(request: Request):
        return {
            "status": "ready", "vehicles": len(request.app.state.vehicles.vehicles),
            "chunks": len(request.app.state.retriever.chunks),
            "demo_kb": request.app.state.retriever.demo_mode,
            "agent_mode": settings.agent_mode,
        }

    @app.get("/api/config")
    def config(request: Request):
        return {
            "agent_mode": settings.agent_mode,
            "demo_kb": request.app.state.retriever.demo_mode,
            "confidence_threshold": settings.confidence_confident_min,
            "hypothesis_threshold": settings.confidence_hypothesis_min,
            "speech_enabled": bool(
                settings.stt_model
                and settings.llm_api_key
                and settings.llm_api_key != "replace_me"
            ),
        }

    @app.post("/api/transcribe")
    async def transcribe(request: Request, language: Literal["ru", "en", "hi"] = "ru"):
        audio = await request.body()
        client = SpeechToTextClient(settings)
        text = await client.transcribe(
            audio,
            request.headers.get("x-audio-filename", "voice.webm"),
            request.headers.get("content-type", "application/octet-stream"),
            language,
        )
        return {"text": text, "language": language}

    @app.get("/api/vehicles")
    def vehicles(request: Request):
        return {"vehicles": request.app.state.vehicles.list()}

    @app.get("/api/vehicles/{vehicle_id}")
    def vehicle(vehicle_id: str, request: Request):
        return request.app.state.tools.get_vehicle_info(vehicle_id)

    @app.post("/api/chat")
    async def chat(payload: ChatRequest, request: Request):
        if payload.vehicle_id:
            request.app.state.vehicles.get(payload.vehicle_id)
        if payload.vehicle_id and payload.session_id:
            request.app.state.vehicles.validate_session(payload.vehicle_id, payload.session_id)
        conversation_id = payload.conversation_id or f"conv-{uuid.uuid4().hex[:12]}"
        result = await request.app.state.agent.handle(
            conversation_id, payload.vehicle_id, payload.session_id,
            payload.message, payload.detail_mode, payload.language,
        )
        result["conversation_id"] = conversation_id
        request.app.state.storage.audit("chat_response", {
            "vehicle_id": payload.vehicle_id, "session_id": payload.session_id,
            "planner": result.get("planner"), "reply": result["reply"],
            "cards": result["cards"],
        }, conversation_id)
        return result

    @app.get("/api/vehicles/{vehicle_id}/history")
    async def history(vehicle_id: str, request: Request):
        return await request.app.state.tools.get_vehicle_history(vehicle_id)

    @app.get("/api/fleet")
    async def fleet(request: Request, refresh: bool = False):
        return await request.app.state.tools.fleet_summary(refresh)

    @app.post("/api/inspections")
    async def inspection(payload: InspectionRequest, request: Request):
        data = InspectionInput.model_validate(payload.model_dump(exclude={"conversation_id"}))
        result = await request.app.state.tools.record_inspection(data, payload.conversation_id)
        request.app.state.storage.audit(
            "inspection_recorded", result, payload.conversation_id,
        )
        return result

    @app.post("/api/drafts/prepare")
    async def prepare_draft(payload: PrepareDraftRequest, request: Request):
        if payload.vehicle_id:
            request.app.state.vehicles.get(payload.vehicle_id)
        if payload.vehicle_id and payload.session_id:
            request.app.state.vehicles.validate_session(
                payload.vehicle_id, payload.session_id
            )
        conversation_id = payload.conversation_id or f"conv-{uuid.uuid4().hex[:12]}"
        result = await request.app.state.agent.prepare_draft(
            conversation_id, payload.vehicle_id, payload.session_id,
        )
        result["conversation_id"] = conversation_id
        request.app.state.storage.audit(
            "prepare_draft", {
                "vehicle_id": payload.vehicle_id,
                "session_id": payload.session_id,
                "reply": result["reply"],
                "cards": result["cards"],
            }, conversation_id,
        )
        return result

    @app.post("/api/drafts/{draft_id}/confirm")
    def confirm(draft_id: str, request: Request, payload: ConfirmRequest | None = None):
        draft = request.app.state.tools.confirm_ticket(
            draft_id,
            urgency=payload.urgency if payload else None,
            warning_acknowledged=payload.warning_acknowledged if payload else False,
        )
        return {
            "draft_id": draft_id,
            "status": draft["status"],
            "ticket": draft["ticket"],
            "requires_warning_ack": draft["requires_warning_ack"],
            "warning_acknowledged": draft["warning_acknowledged"],
        }

    @app.post("/api/drafts/{draft_id}/submit")
    async def submit(draft_id: str, request: Request):
        result = await request.app.state.tools.submit_ticket(draft_id)
        return result

    @app.post("/api/drafts/{draft_id}/steps")
    def step(draft_id: str, payload: StepRequest, request: Request):
        if not request.app.state.storage.get_draft(draft_id):
            raise HTTPException(404, "draft not found")
        request.app.state.storage.set_step(draft_id, payload.step, payload.done)
        return {"draft_id": draft_id, "step": payload.step, "done": payload.done}

    return app


app = create_app()
