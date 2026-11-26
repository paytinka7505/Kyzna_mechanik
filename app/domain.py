from typing import Any, Literal

from pydantic import BaseModel, Field


Status = Literal["normal", "anomaly", "check_failed"]
SignalQuality = Literal["good", "warning", "bad"]
Urgency = Literal["low", "medium", "high"]


class DiagnoseRequest(BaseModel):
    vehicle_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)


class MLDiagnosis(BaseModel):
    vehicle_id: str
    session_id: str
    status: Status
    anomaly_type: str | None = None
    anomaly_title: str | None = None
    anomaly_score: float | None = Field(default=None, ge=0, le=1)
    confidence: float | None = Field(default=None, ge=0, le=1)
    signal_quality: SignalQuality
    description: str
    model_version: str


class ManualReference(BaseModel):
    manual: str = Field(min_length=1)
    pdf_page: int = Field(ge=1)


class TicketPayload(BaseModel):
    vehicle_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    anomaly_type: str = Field(min_length=1)
    conclusion: str = Field(min_length=1)
    urgency: Urgency
    operations: list[str] = Field(min_length=1)
    spare_parts: list[str] = Field(default_factory=list)
    references: list[ManualReference] = Field(min_length=1)


class ToolError(Exception):
    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": False,
            "error": {
                "code": self.code,
                "message": self.message,
                "retryable": self.retryable,
            },
        }
