"""
agentsre/api/models.py

Pydantic models for API request/response schemas.
These are separate from the engine's dataclasses so the API contract can
evolve independently of the internal investigation representation.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class AlertPayload(BaseModel):
    """Incoming alert that triggers an investigation."""

    service: str = Field(..., description="Service name (e.g., 'payment-service')")
    metric: str = Field(..., description="Metric that triggered the alert")
    value: float = Field(..., description="Current metric value")
    threshold: float = Field(..., description="Threshold that was breached")
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        description="Alert timestamp in ISO format",
    )


class TriggerRequest(BaseModel):
    """Request body for POST /demo/trigger."""

    scenario: str = Field(
        default="db_driver_regression",
        description="Scenario ID from demo/scenarios.json",
    )


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class StepType(str, Enum):
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    REASONING = "reasoning"
    DIAGNOSIS = "diagnosis"


class InvestigationStepResponse(BaseModel):
    """A single step in the investigation timeline."""

    step_number: int
    type: StepType
    tool_name: str | None = None
    tool_input: dict | None = None
    summary: str
    timestamp: str
    duration_ms: int = 0


class DiagnosisResponse(BaseModel):
    """The agent's final root cause diagnosis."""

    root_cause: str
    confidence: str
    evidence: list[str]
    recommended_fix: list[str]
    similar_incidents: list[dict]


class InvestigationResponse(BaseModel):
    """Full investigation state returned by GET /investigation/{id}."""

    id: str
    status: str
    alert: AlertPayload
    steps: list[InvestigationStepResponse]
    diagnosis: DiagnosisResponse | None = None
    total_tokens: int = 0
    total_duration_ms: int = 0
    iterations: int = 0
    error: str | None = None


class InvestigateStartResponse(BaseModel):
    """Response from POST /investigate."""

    investigation_id: str
    status: str = "running"
    message: str = "Investigation started"


class WebSocketMessage(BaseModel):
    """Message sent over WebSocket during an active investigation."""

    type: str  # "step" | "complete" | "error" | "ping"
    investigation_id: str
    step: InvestigationStepResponse | None = None
    investigation: InvestigationResponse | None = None
    error: str | None = None
