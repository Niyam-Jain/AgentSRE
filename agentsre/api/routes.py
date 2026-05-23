"""
agentsre/api/routes.py

API endpoints for AgentSRE:
  POST /investigate            Start a new investigation
  GET  /investigation/{id}     Get investigation status / results
  WS   /ws/investigation/{id}  Stream live investigation steps
  POST /demo/trigger           Trigger a demo scenario
  GET  /scenarios              List available demo scenarios
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect

from agentsre.agent.engine import (
    Investigation,
    InvestigationStatus,
    InvestigationStep,
    investigate,
)
from agentsre.api.dependencies import get_settings
from agentsre.api.models import (
    AlertPayload,
    DiagnosisResponse,
    InvestigateStartResponse,
    InvestigationResponse,
    InvestigationStepResponse,
    TriggerRequest,
    WebSocketMessage,
)
from agentsre.config import Settings

logger = logging.getLogger(__name__)

router = APIRouter()

# ---------------------------------------------------------------------------
# In-memory store (one process; replaced by a real store in production)
# ---------------------------------------------------------------------------

_investigations: dict[str, Investigation] = {}
_websocket_clients: dict[str, list[WebSocket]] = {}

_SCENARIOS_PATH = Path(__file__).parent.parent.parent / "demo" / "scenarios.json"


# ---------------------------------------------------------------------------
# Conversion helpers
# ---------------------------------------------------------------------------


def _step_to_response(step: InvestigationStep, step_number: int) -> InvestigationStepResponse:
    ts = step.timestamp.isoformat().replace("+00:00", "Z")
    if not ts.endswith("Z"):
        ts += "Z"
    return InvestigationStepResponse(
        step_number=step_number,
        type=step.type.value,
        tool_name=step.tool_name,
        tool_input=step.tool_input,
        summary=step.content,
        timestamp=ts,
        duration_ms=int(step.duration_ms or 0),
    )


def _investigation_to_response(inv: Investigation) -> InvestigationResponse:
    diagnosis = None
    if inv.diagnosis:
        diagnosis = DiagnosisResponse(
            root_cause=inv.diagnosis.root_cause,
            confidence=inv.diagnosis.confidence,
            evidence=inv.diagnosis.evidence,
            recommended_fix=inv.diagnosis.recommended_fix,
            similar_incidents=[{"title": s} for s in inv.diagnosis.similar_incidents],
        )

    status = inv.status.value if hasattr(inv.status, "value") else str(inv.status)

    return InvestigationResponse(
        id=inv.id,
        status=status,
        alert=AlertPayload(**inv.alert),
        steps=[_step_to_response(s, i) for i, s in enumerate(inv.steps, 1)],
        diagnosis=diagnosis,
        total_tokens=0,
        total_duration_ms=0,
        iterations=inv.iterations_used,
        error=inv.error,
    )


# ---------------------------------------------------------------------------
# WebSocket broadcast helpers
# ---------------------------------------------------------------------------


async def _broadcast_step(investigation_id: str, step: InvestigationStep, step_number: int) -> None:
    clients = _websocket_clients.get(investigation_id, [])
    if not clients:
        return

    msg = WebSocketMessage(
        type="step",
        investigation_id=investigation_id,
        step=_step_to_response(step, step_number),
    )
    payload = msg.model_dump()

    dead: list[WebSocket] = []
    for ws in clients:
        try:
            await ws.send_json(payload)
        except Exception:
            dead.append(ws)

    for ws in dead:
        try:
            _websocket_clients[investigation_id].remove(ws)
        except ValueError:
            pass


async def _broadcast_complete(inv: Investigation) -> None:
    clients = _websocket_clients.get(inv.id, [])
    if not clients:
        return

    msg = WebSocketMessage(
        type="complete",
        investigation_id=inv.id,
        investigation=_investigation_to_response(inv),
    )
    payload = msg.model_dump()

    for ws in clients:
        try:
            await ws.send_json(payload)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# POST /investigate
# ---------------------------------------------------------------------------


@router.post("/investigate", response_model=InvestigateStartResponse)
async def start_investigation(
    alert: AlertPayload,
    settings: Settings = Depends(get_settings),
) -> InvestigateStartResponse:
    """
    Start a new incident investigation asynchronously.

    Returns an investigation ID immediately. Connect to
    GET /investigation/{id} or WS /ws/investigation/{id} to follow progress.
    """
    inv_id = str(uuid.uuid4())
    alert_dict = alert.model_dump()

    # Store a running placeholder so callers can GET it right away
    _investigations[inv_id] = Investigation(
        id=inv_id,
        alert=alert_dict,
        status=InvestigationStatus.RUNNING,
    )

    async def run_investigation() -> None:
        step_counter = 0

        async def on_step(step: InvestigationStep) -> None:
            nonlocal step_counter
            step_counter += 1
            # Keep the placeholder steps up to date for late WebSocket connects
            _investigations[inv_id].steps.append(step)
            await _broadcast_step(inv_id, step, step_counter)

        try:
            result = await investigate(
                alert_dict,
                settings,
                on_step=on_step,
                investigation_id=inv_id,
            )
            _investigations[inv_id] = result
            await _broadcast_complete(result)
        except Exception as exc:
            logger.error("Background investigation %s failed: %s", inv_id, exc, exc_info=True)
            _investigations[inv_id].status = InvestigationStatus.ERROR
            _investigations[inv_id].error = str(exc)

    asyncio.create_task(run_investigation())

    return InvestigateStartResponse(
        investigation_id=inv_id,
        status="running",
        message="Investigation started. Connect to WebSocket for live updates.",
    )


# ---------------------------------------------------------------------------
# GET /investigation/{id}
# ---------------------------------------------------------------------------


@router.get("/investigation/{investigation_id}", response_model=InvestigationResponse)
async def get_investigation(investigation_id: str) -> InvestigationResponse:
    """Get the current state of an investigation (running or complete)."""
    if investigation_id not in _investigations:
        raise HTTPException(status_code=404, detail="Investigation not found")
    return _investigation_to_response(_investigations[investigation_id])


# ---------------------------------------------------------------------------
# WS /ws/investigation/{id}
# ---------------------------------------------------------------------------


@router.websocket("/ws/investigation/{investigation_id}")
async def investigation_websocket(websocket: WebSocket, investigation_id: str) -> None:
    """
    Stream live investigation step updates.

    Connect before or after POST /investigate. If the investigation has
    already produced steps, they are replayed immediately on connect.
    """
    await websocket.accept()

    if investigation_id not in _websocket_clients:
        _websocket_clients[investigation_id] = []
    _websocket_clients[investigation_id].append(websocket)

    logger.info("WebSocket client connected for investigation %s", investigation_id)

    try:
        # Replay any steps that already arrived before this client connected
        if investigation_id in _investigations:
            inv = _investigations[investigation_id]
            for i, step in enumerate(inv.steps, 1):
                msg = WebSocketMessage(
                    type="step",
                    investigation_id=investigation_id,
                    step=_step_to_response(step, i),
                )
                await websocket.send_json(msg.model_dump())

            if inv.status in (InvestigationStatus.COMPLETE, InvestigationStatus.ERROR):
                msg = WebSocketMessage(
                    type="complete",
                    investigation_id=investigation_id,
                    investigation=_investigation_to_response(inv),
                )
                await websocket.send_json(msg.model_dump())

        # Keep the connection alive, handling client pings / close frames
        while True:
            try:
                await asyncio.wait_for(websocket.receive_text(), timeout=120.0)
            except asyncio.TimeoutError:
                try:
                    await websocket.send_json(
                        {"type": "ping", "investigation_id": investigation_id}
                    )
                except Exception:
                    break

    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected from investigation %s", investigation_id)
    except Exception as exc:
        logger.error("WebSocket error for investigation %s: %s", investigation_id, exc)
    finally:
        clients = _websocket_clients.get(investigation_id, [])
        try:
            clients.remove(websocket)
        except ValueError:
            pass


# ---------------------------------------------------------------------------
# POST /demo/trigger
# ---------------------------------------------------------------------------


@router.post("/demo/trigger", response_model=InvestigateStartResponse)
async def trigger_demo(
    request: TriggerRequest,
    settings: Settings = Depends(get_settings),
) -> InvestigateStartResponse:
    """Trigger a pre-built demo scenario by ID."""
    if not _SCENARIOS_PATH.exists():
        raise HTTPException(status_code=500, detail="Scenarios file not found")

    with _SCENARIOS_PATH.open() as f:
        scenarios_data = json.load(f)

    scenario = next(
        (s for s in scenarios_data.get("scenarios", []) if s["id"] == request.scenario),
        None,
    )
    if scenario is None:
        available = [s["id"] for s in scenarios_data.get("scenarios", [])]
        raise HTTPException(
            status_code=404,
            detail=f"Scenario '{request.scenario}' not found. Available: {available}",
        )

    alert = AlertPayload(**scenario["alert"])
    return await start_investigation(alert, settings)


# ---------------------------------------------------------------------------
# GET /scenarios
# ---------------------------------------------------------------------------


@router.get("/scenarios")
async def list_scenarios() -> dict:
    """List all available demo scenarios."""
    if not _SCENARIOS_PATH.exists():
        return {"scenarios": []}
    with _SCENARIOS_PATH.open() as f:
        return json.load(f)
