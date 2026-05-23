"""
tests/test_api/test_routes.py

Integration tests for agentsre/api/routes.py.

Uses httpx.AsyncClient with ASGITransport for HTTP endpoints and
starlette.testclient.TestClient for the WebSocket endpoint (which is sync).
investigate() is mocked so no real API calls are made.
"""

from __future__ import annotations

import datetime
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from starlette.testclient import TestClient

from agentsre.agent.engine import (
    Diagnosis,
    Investigation,
    InvestigationStatus,
    InvestigationStep,
    StepType,
)
from agentsre.api import routes
from agentsre.api.dependencies import get_settings
from agentsre.api.main import create_app
from agentsre.api.routes import _investigation_to_response, _step_to_response
from agentsre.config import Settings

# ---------------------------------------------------------------------------
# Test settings (no real API keys required)
# ---------------------------------------------------------------------------

_TEST_SETTINGS = Settings(
    anthropic_api_key="test-anthropic",
    openai_api_key="test-openai",
    dd_api_key="test-dd",
    dd_app_key="test-dd-app",
    nimble_api_key="test-nimble",
)


# ---------------------------------------------------------------------------
# App fixture with dependency override + lifespan disabled
# ---------------------------------------------------------------------------


@pytest.fixture()
def app():
    test_app = create_app()
    test_app.dependency_overrides[get_settings] = lambda: _TEST_SETTINGS
    return test_app


@pytest.fixture()
def sync_client(app):
    """Synchronous TestClient (needed for WebSocket tests).

    raise_server_exceptions=False because lifespan LLM Observability init
    will log a warning (no real API keys in tests) but must not fail.
    """
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture()
async def client(app):
    """Async HTTP client for all non-WebSocket tests."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# ---------------------------------------------------------------------------
# Auto-clear in-memory store between tests
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def clear_store():
    routes._investigations.clear()
    routes._websocket_clients.clear()
    yield
    routes._investigations.clear()
    routes._websocket_clients.clear()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_ALERT_PAYLOAD = {
    "service": "payment-service",
    "metric": "p99_latency",
    "value": 5200.0,
    "threshold": 1000.0,
}

_ALERT_DICT = {**_ALERT_PAYLOAD, "timestamp": "2024-01-01T00:00:00Z"}


def _make_step(step_type: StepType = StepType.REASONING, content: str = "Analysing logs") -> InvestigationStep:
    return InvestigationStep(
        type=step_type,
        content=content,
        timestamp=datetime.datetime(2024, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc),
    )


def _make_diagnosis() -> Diagnosis:
    return Diagnosis(
        root_cause="Connection pool exhausted",
        confidence="high",
        evidence=["Datadog: pool errors at 14:32"],
        recommended_fix=["Restart pods"],
        similar_incidents=["INC-042: pool exhaustion 2023-11"],
        raw_text="ROOT CAUSE: Connection pool exhausted\nCONFIDENCE: high",
    )


def _make_investigation(
    inv_id: str = "test-id",
    status: InvestigationStatus = InvestigationStatus.COMPLETE,
    with_diagnosis: bool = True,
    steps: list[InvestigationStep] | None = None,
) -> Investigation:
    return Investigation(
        id=inv_id,
        alert=_ALERT_DICT,
        status=status,
        steps=steps or [_make_step()],
        diagnosis=_make_diagnosis() if with_diagnosis else None,
        iterations_used=2,
        error=None,
    )


def _mock_investigate(inv_id_ref: list[str] | None = None):
    """Return an AsyncMock for investigate() that resolves to a complete Investigation."""

    async def _fake_investigate(alert, settings, on_step=None, investigation_id=None, **kwargs):
        inv = _make_investigation(inv_id=investigation_id or "bg-id")
        if inv_id_ref is not None:
            inv_id_ref.append(inv.id)
        return inv

    return _fake_investigate


# ---------------------------------------------------------------------------
# GET /health
# ---------------------------------------------------------------------------


class TestHealth:
    async def test_returns_ok(self, client: AsyncClient):
        r = await client.get("/health")
        assert r.status_code == 200
        assert r.json() == {"status": "ok", "service": "agentsre"}


# ---------------------------------------------------------------------------
# GET /scenarios
# ---------------------------------------------------------------------------


class TestListScenarios:
    async def test_returns_scenario_list(self, client: AsyncClient):
        r = await client.get("/scenarios")
        assert r.status_code == 200
        data = r.json()
        assert "scenarios" in data
        assert len(data["scenarios"]) >= 1

    async def test_scenario_has_required_fields(self, client: AsyncClient):
        r = await client.get("/scenarios")
        scenario = r.json()["scenarios"][0]
        assert "id" in scenario
        assert "name" in scenario
        assert "alert" in scenario

    async def test_db_driver_regression_present(self, client: AsyncClient):
        r = await client.get("/scenarios")
        ids = [s["id"] for s in r.json()["scenarios"]]
        assert "db_driver_regression" in ids


# ---------------------------------------------------------------------------
# POST /investigate
# ---------------------------------------------------------------------------


class TestStartInvestigation:
    async def test_valid_payload_returns_investigation_id(self, client: AsyncClient):
        with patch("agentsre.api.routes.investigate", new=_mock_investigate()):
            r = await client.post("/investigate", json=_ALERT_PAYLOAD)

        assert r.status_code == 200
        body = r.json()
        assert "investigation_id" in body
        assert body["status"] == "running"

    async def test_id_is_stored_in_investigations(self, client: AsyncClient):
        with patch("agentsre.api.routes.investigate", new=_mock_investigate()):
            r = await client.post("/investigate", json=_ALERT_PAYLOAD)

        inv_id = r.json()["investigation_id"]
        assert inv_id in routes._investigations

    async def test_missing_required_field_returns_422(self, client: AsyncClient):
        r = await client.post("/investigate", json={"service": "svc"})
        assert r.status_code == 422

    async def test_missing_service_returns_422(self, client: AsyncClient):
        r = await client.post(
            "/investigate",
            json={"metric": "p99", "value": 100.0, "threshold": 50.0},
        )
        assert r.status_code == 422

    async def test_timestamp_defaults_when_omitted(self, client: AsyncClient):
        with patch("agentsre.api.routes.investigate", new=_mock_investigate()):
            r = await client.post("/investigate", json=_ALERT_PAYLOAD)
        assert r.status_code == 200
        inv_id = r.json()["investigation_id"]
        stored = routes._investigations[inv_id]
        assert "timestamp" in stored.alert


# ---------------------------------------------------------------------------
# GET /investigation/{id}
# ---------------------------------------------------------------------------


class TestGetInvestigation:
    async def test_unknown_id_returns_404(self, client: AsyncClient):
        r = await client.get("/investigation/does-not-exist")
        assert r.status_code == 404

    async def test_running_investigation_returns_200(self, client: AsyncClient):
        inv = _make_investigation(inv_id="run-id", status=InvestigationStatus.RUNNING, with_diagnosis=False)
        routes._investigations["run-id"] = inv

        r = await client.get("/investigation/run-id")
        assert r.status_code == 200
        body = r.json()
        assert body["id"] == "run-id"
        assert body["status"] == "running"
        assert body["diagnosis"] is None

    async def test_complete_investigation_includes_diagnosis(self, client: AsyncClient):
        inv = _make_investigation(inv_id="done-id")
        routes._investigations["done-id"] = inv

        r = await client.get("/investigation/done-id")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "complete"
        assert body["diagnosis"] is not None
        assert "root_cause" in body["diagnosis"]
        assert body["diagnosis"]["confidence"] == "high"

    async def test_steps_serialised_correctly(self, client: AsyncClient):
        step = _make_step(StepType.TOOL_CALL, "calling datadog")
        step.tool_name = "datadog_search_logs"
        inv = _make_investigation(inv_id="step-id", steps=[step])
        routes._investigations["step-id"] = inv

        r = await client.get("/investigation/step-id")
        body = r.json()
        assert len(body["steps"]) == 1
        s = body["steps"][0]
        assert s["step_number"] == 1
        assert s["type"] == "tool_call"
        assert s["tool_name"] == "datadog_search_logs"
        assert s["summary"] == "calling datadog"

    async def test_error_investigation_has_error_field(self, client: AsyncClient):
        inv = Investigation(
            id="err-id",
            alert=_ALERT_DICT,
            status=InvestigationStatus.ERROR,
            error="Anthropic API timed out",
        )
        routes._investigations["err-id"] = inv

        r = await client.get("/investigation/err-id")
        body = r.json()
        assert body["status"] == "error"
        assert body["error"] == "Anthropic API timed out"


# ---------------------------------------------------------------------------
# POST /demo/trigger
# ---------------------------------------------------------------------------


class TestTriggerDemo:
    async def test_valid_scenario_starts_investigation(self, client: AsyncClient):
        with patch("agentsre.api.routes.investigate", new=_mock_investigate()):
            r = await client.post(
                "/demo/trigger", json={"scenario": "db_driver_regression"}
            )

        assert r.status_code == 200
        assert "investigation_id" in r.json()

    async def test_invalid_scenario_returns_404(self, client: AsyncClient):
        r = await client.post("/demo/trigger", json={"scenario": "nonexistent_scenario"})
        assert r.status_code == 404
        detail = r.json()["detail"]
        assert "nonexistent_scenario" in detail
        # Available IDs should be listed
        assert "db_driver_regression" in detail

    async def test_default_scenario_is_db_driver_regression(self, client: AsyncClient):
        with patch("agentsre.api.routes.investigate", new=_mock_investigate()):
            # TriggerRequest defaults to "db_driver_regression"
            r = await client.post("/demo/trigger", json={})

        assert r.status_code == 200


# ---------------------------------------------------------------------------
# _investigation_to_response / _step_to_response (unit tests)
# ---------------------------------------------------------------------------


class TestConversionHelpers:
    def test_step_to_response_maps_content_to_summary(self):
        step = _make_step(StepType.REASONING, "I suspect the DB is overloaded")
        resp = _step_to_response(step, step_number=3)
        assert resp.summary == "I suspect the DB is overloaded"
        assert resp.step_number == 3
        assert resp.type.value == "reasoning"

    def test_step_to_response_duration_defaults_to_zero(self):
        step = _make_step()
        resp = _step_to_response(step, step_number=1)
        assert resp.duration_ms == 0

    def test_investigation_to_response_running_no_diagnosis(self):
        inv = _make_investigation(status=InvestigationStatus.RUNNING, with_diagnosis=False)
        resp = _investigation_to_response(inv)
        assert resp.status == "running"
        assert resp.diagnosis is None

    def test_investigation_to_response_complete_with_diagnosis(self):
        inv = _make_investigation()
        resp = _investigation_to_response(inv)
        assert resp.status == "complete"
        assert resp.diagnosis is not None
        assert resp.diagnosis.root_cause == "Connection pool exhausted"

    def test_similar_incidents_converted_to_dicts(self):
        inv = _make_investigation()
        resp = _investigation_to_response(inv)
        assert isinstance(resp.diagnosis.similar_incidents, list)
        assert isinstance(resp.diagnosis.similar_incidents[0], dict)
        assert "title" in resp.diagnosis.similar_incidents[0]

    def test_steps_are_numbered_from_one(self):
        steps = [_make_step(), _make_step(StepType.TOOL_CALL)]
        inv = _make_investigation(steps=steps)
        resp = _investigation_to_response(inv)
        assert resp.steps[0].step_number == 1
        assert resp.steps[1].step_number == 2


# ---------------------------------------------------------------------------
# WebSocket — synchronous (TestClient handles its own event loop)
# ---------------------------------------------------------------------------


class TestWebSocket:
    def test_completed_investigation_replayed_on_connect(self, sync_client: TestClient):
        inv = _make_investigation(inv_id="ws-done")
        routes._investigations["ws-done"] = inv

        with sync_client.websocket_connect("/ws/investigation/ws-done") as ws:
            # Expect step messages then a complete message
            messages = []
            for _ in range(len(inv.steps) + 1):  # steps + complete
                messages.append(ws.receive_json())

        types = [m["type"] for m in messages]
        assert "step" in types
        assert "complete" in types

    def test_unknown_investigation_stays_connected(self, sync_client: TestClient):
        with sync_client.websocket_connect("/ws/investigation/unknown-ws") as ws:
            # No messages sent for unknown investigation; send ping to keep alive
            ws.send_text("ping")
            # Connection should stay open (no disconnect exception)
