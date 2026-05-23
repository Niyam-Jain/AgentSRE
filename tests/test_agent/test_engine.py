"""
tests/test_agent/test_engine.py

Unit tests for agentsre/agent/engine.py.

All external calls are mocked: the Anthropic client via unittest.mock and
the ToolDispatcher via a patched execute method. No real API keys or network
access required.

Covers:
  - Immediate text diagnosis (end_turn on first call)
  - Tool-use → diagnosis flow across two iterations
  - Max iteration enforcement (loop stops, diagnosis produced)
  - Parallel tool dispatch (asyncio.gather called with multiple tools)
  - Tools omitted on final iteration
  - Forcing text injected when next iteration is last
  - Tool errors returned without crashing the loop
  - _parse_diagnosis field extraction
  - WebSocket broadcast calls per step
  - InvestigationStatus.ERROR on Anthropic API failure
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from agentsre.agent.engine import (
    InvestigationStatus,
    StepType,
    _parse_diagnosis,
    _summarize_tool_result,
    investigate,
)
from agentsre.config import Settings

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

ALERT = {
    "service": "payment-service",
    "metric": "p99_latency",
    "value": "5200ms",
    "threshold": "1000ms",
    "timestamp": "2024-01-01T00:00:00Z",
}

MINIMAL_SETTINGS = Settings(
    anthropic_api_key="test-anthropic-key",
    openai_api_key="test-openai-key",
    dd_api_key="test-dd-key",
    dd_app_key="test-dd-app-key",
    nimble_api_key="test-nimble-key",
    max_agent_iterations=4,
)


def _text_block(text: str):
    return SimpleNamespace(type="text", text=text)


def _tool_use_block(name: str, input_data: dict, block_id: str = "tu_001"):
    return SimpleNamespace(type="tool_use", id=block_id, name=name, input=input_data)


def _make_response(content: list, stop_reason: str = "end_turn"):
    response = MagicMock()
    response.content = content
    response.stop_reason = stop_reason
    return response


SAMPLE_DIAGNOSIS_TEXT = """\
ROOT CAUSE: Database connection pool exhausted due to connection leak in payment handler

CONFIDENCE: high

EVIDENCE:
- Datadog logs: 'connection pool exhausted' errors starting at 00:05 UTC
- APM traces: POST /api/payments averaging 4800ms, timing out at DB layer
- ClickHouse: Similar incident INC-2023-042 found with identical symptoms

RECOMMENDED FIX:
1. Restart payment-service pods to clear leaked connections
2. Deploy hotfix to close connections in finally blocks
3. Set pool_size=20 and max_overflow=5 in SQLAlchemy config

SIMILAR PAST INCIDENTS:
- INC-2023-042: Database connection pool exhaustion (2023-11-14)
"""


# ---------------------------------------------------------------------------
# _parse_diagnosis
# ---------------------------------------------------------------------------


class TestParseDiagnosis:
    def test_extracts_root_cause(self):
        d = _parse_diagnosis(SAMPLE_DIAGNOSIS_TEXT)
        assert "connection pool exhausted" in d.root_cause.lower()

    def test_extracts_confidence(self):
        d = _parse_diagnosis(SAMPLE_DIAGNOSIS_TEXT)
        assert d.confidence == "high"

    def test_extracts_evidence_items(self):
        d = _parse_diagnosis(SAMPLE_DIAGNOSIS_TEXT)
        assert len(d.evidence) == 3
        assert any("connection pool exhausted" in e for e in d.evidence)

    def test_extracts_recommended_fix_steps(self):
        d = _parse_diagnosis(SAMPLE_DIAGNOSIS_TEXT)
        assert len(d.recommended_fix) == 3
        assert any("Restart" in step for step in d.recommended_fix)

    def test_extracts_similar_incidents(self):
        d = _parse_diagnosis(SAMPLE_DIAGNOSIS_TEXT)
        assert len(d.similar_incidents) == 1
        assert "INC-2023-042" in d.similar_incidents[0]

    def test_preserves_raw_text(self):
        d = _parse_diagnosis(SAMPLE_DIAGNOSIS_TEXT)
        assert d.raw_text == SAMPLE_DIAGNOSIS_TEXT

    def test_none_found_similar_incidents(self):
        text = (
            "ROOT CAUSE: CPU spike\nCONFIDENCE: low\n"
            "EVIDENCE:\n- Datadog: high CPU\n"
            "RECOMMENDED FIX:\n1. Scale up\n"
            "SIMILAR PAST INCIDENTS:\n- None found\n"
        )
        d = _parse_diagnosis(text)
        assert d.similar_incidents == []

    def test_missing_fields_use_defaults(self):
        d = _parse_diagnosis("No structured data here.")
        assert "unable to determine" in d.root_cause.lower()
        assert d.confidence == "low"
        assert d.evidence == []
        assert d.recommended_fix == []


# ---------------------------------------------------------------------------
# _summarize_tool_result
# ---------------------------------------------------------------------------


class TestSummarizeToolResult:
    def test_error_result(self):
        s = _summarize_tool_result("datadog_search_logs", {"success": False, "error": "timeout"})
        assert "Error" in s
        assert "timeout" in s

    def test_list_result(self):
        s = _summarize_tool_result("datadog_search_logs", {"success": True, "data": [1, 2, 3]})
        assert "3 result(s)" in s

    def test_metric_dict_result(self):
        s = _summarize_tool_result(
            "datadog_query_metric", {"success": True, "data": {"point_count": 60}}
        )
        assert "60" in s

    def test_none_data(self):
        s = _summarize_tool_result("clickhouse_get_runbook", {"success": True, "data": None})
        assert "No data found" in s


# ---------------------------------------------------------------------------
# investigate() — happy path: immediate text response
# ---------------------------------------------------------------------------


class TestInvestigateImmediateDiagnosis:
    async def test_returns_complete_on_end_turn(self):
        mock_response = _make_response(
            [_text_block(SAMPLE_DIAGNOSIS_TEXT)], stop_reason="end_turn"
        )

        with (
            patch("agentsre.agent.engine.anthropic.AsyncAnthropic") as mock_anthropic,
            patch("agentsre.agent.engine.ToolDispatcher") as mock_dispatcher_cls,
        ):
            mock_client = AsyncMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create = AsyncMock(return_value=mock_response)
            mock_dispatcher_cls.return_value = MagicMock(close=MagicMock())

            result = await investigate(ALERT, MINIMAL_SETTINGS, max_iterations=4)

        assert result.status == InvestigationStatus.COMPLETE
        assert result.diagnosis is not None
        assert result.iterations_used == 1
        assert result.error is None

    async def test_reasoning_step_recorded(self):
        mock_response = _make_response(
            [_text_block(SAMPLE_DIAGNOSIS_TEXT)], stop_reason="end_turn"
        )

        with (
            patch("agentsre.agent.engine.anthropic.AsyncAnthropic") as mock_anthropic,
            patch("agentsre.agent.engine.ToolDispatcher") as mock_dispatcher_cls,
        ):
            mock_client = AsyncMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create = AsyncMock(return_value=mock_response)
            mock_dispatcher_cls.return_value = MagicMock(close=MagicMock())

            result = await investigate(ALERT, MINIMAL_SETTINGS, max_iterations=4)

        reasoning_steps = [s for s in result.steps if s.type == StepType.REASONING]
        assert len(reasoning_steps) == 1
        assert "ROOT CAUSE" in reasoning_steps[0].content


# ---------------------------------------------------------------------------
# investigate() — tool use then diagnosis
# ---------------------------------------------------------------------------


class TestInvestigateWithToolUse:
    async def test_tool_use_then_diagnosis(self):
        tool_response = _make_response(
            [
                _text_block("Investigating logs first."),
                _tool_use_block("datadog_search_logs", {"query": "error", "service": "payment-service", "timeframe": "1h"}),
            ],
            stop_reason="tool_use",
        )
        final_response = _make_response(
            [_text_block(SAMPLE_DIAGNOSIS_TEXT)], stop_reason="end_turn"
        )

        with (
            patch("agentsre.agent.engine.anthropic.AsyncAnthropic") as mock_anthropic,
            patch("agentsre.agent.engine.ToolDispatcher") as mock_dispatcher_cls,
        ):
            mock_client = AsyncMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create = AsyncMock(
                side_effect=[tool_response, final_response]
            )

            mock_dispatcher = MagicMock()
            mock_dispatcher.execute = AsyncMock(
                return_value={"success": True, "data": [], "error": None}
            )
            mock_dispatcher.close = MagicMock()
            mock_dispatcher_cls.return_value = mock_dispatcher

            result = await investigate(ALERT, MINIMAL_SETTINGS, max_iterations=4)

        assert result.status == InvestigationStatus.COMPLETE
        assert result.iterations_used == 2
        mock_dispatcher.execute.assert_called_once_with(
            "datadog_search_logs",
            {"query": "error", "service": "payment-service", "timeframe": "1h"},
        )

    async def test_tool_call_step_recorded(self):
        tool_response = _make_response(
            [_tool_use_block("datadog_get_traces", {"service": "svc", "timeframe": "1h"})],
            stop_reason="tool_use",
        )
        final_response = _make_response(
            [_text_block(SAMPLE_DIAGNOSIS_TEXT)], stop_reason="end_turn"
        )

        with (
            patch("agentsre.agent.engine.anthropic.AsyncAnthropic") as mock_anthropic,
            patch("agentsre.agent.engine.ToolDispatcher") as mock_dispatcher_cls,
        ):
            mock_client = AsyncMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create = AsyncMock(
                side_effect=[tool_response, final_response]
            )
            mock_dispatcher = MagicMock()
            mock_dispatcher.execute = AsyncMock(
                return_value={"success": True, "data": [], "error": None}
            )
            mock_dispatcher.close = MagicMock()
            mock_dispatcher_cls.return_value = mock_dispatcher

            result = await investigate(ALERT, MINIMAL_SETTINGS, max_iterations=4)

        tool_call_steps = [s for s in result.steps if s.type == StepType.TOOL_CALL]
        assert len(tool_call_steps) == 1
        assert tool_call_steps[0].tool_name == "datadog_get_traces"


# ---------------------------------------------------------------------------
# investigate() — max iterations
# ---------------------------------------------------------------------------


class TestInvestigateMaxIterations:
    async def test_stops_at_max_iterations(self):
        # Every call returns a tool_use — engine must stop and parse at max_iter
        tool_response = _make_response(
            [_tool_use_block("datadog_search_logs", {"query": "*", "service": "svc", "timeframe": "1h"})],
            stop_reason="tool_use",
        )
        # Final iteration: engine omits tools, Claude returns text
        final_text_response = _make_response(
            [_text_block(SAMPLE_DIAGNOSIS_TEXT)], stop_reason="end_turn"
        )

        with (
            patch("agentsre.agent.engine.anthropic.AsyncAnthropic") as mock_anthropic,
            patch("agentsre.agent.engine.ToolDispatcher") as mock_dispatcher_cls,
        ):
            mock_client = AsyncMock()
            mock_anthropic.return_value = mock_client
            # First 3 calls return tool_use, 4th (final) returns text
            mock_client.messages.create = AsyncMock(
                side_effect=[tool_response, tool_response, tool_response, final_text_response]
            )
            mock_dispatcher = MagicMock()
            mock_dispatcher.execute = AsyncMock(
                return_value={"success": True, "data": [], "error": None}
            )
            mock_dispatcher.close = MagicMock()
            mock_dispatcher_cls.return_value = mock_dispatcher

            result = await investigate(ALERT, MINIMAL_SETTINGS, max_iterations=4)

        assert result.iterations_used == 4
        assert result.status == InvestigationStatus.COMPLETE
        assert result.diagnosis is not None

    async def test_tools_omitted_on_final_iteration(self):
        tool_response = _make_response(
            [_tool_use_block("datadog_search_logs", {"query": "*", "service": "svc", "timeframe": "1h"})],
            stop_reason="tool_use",
        )
        final_text_response = _make_response(
            [_text_block(SAMPLE_DIAGNOSIS_TEXT)], stop_reason="end_turn"
        )

        create_calls = []

        async def capture_create(**kwargs):
            create_calls.append(kwargs)
            if len(create_calls) == 1:
                return tool_response
            return final_text_response

        with (
            patch("agentsre.agent.engine.anthropic.AsyncAnthropic") as mock_anthropic,
            patch("agentsre.agent.engine.ToolDispatcher") as mock_dispatcher_cls,
        ):
            mock_client = AsyncMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create = capture_create
            mock_dispatcher = MagicMock()
            mock_dispatcher.execute = AsyncMock(
                return_value={"success": True, "data": [], "error": None}
            )
            mock_dispatcher.close = MagicMock()
            mock_dispatcher_cls.return_value = mock_dispatcher

            await investigate(ALERT, MINIMAL_SETTINGS, max_iterations=2)

        # First call should have tools; second (final) should not
        assert "tools" in create_calls[0]
        assert "tools" not in create_calls[1]


# ---------------------------------------------------------------------------
# investigate() — parallel tool dispatch
# ---------------------------------------------------------------------------


class TestParallelToolDispatch:
    async def test_multiple_tools_dispatched_concurrently(self):
        tool_response = _make_response(
            [
                _tool_use_block("datadog_search_logs", {"query": "error", "service": "svc", "timeframe": "1h"}, "tu_001"),
                _tool_use_block("datadog_get_traces", {"service": "svc", "timeframe": "1h"}, "tu_002"),
            ],
            stop_reason="tool_use",
        )
        final_response = _make_response(
            [_text_block(SAMPLE_DIAGNOSIS_TEXT)], stop_reason="end_turn"
        )

        dispatched: list[str] = []

        async def mock_execute(tool_name, _):
            dispatched.append(tool_name)
            return {"success": True, "data": [], "error": None}

        with (
            patch("agentsre.agent.engine.anthropic.AsyncAnthropic") as mock_anthropic,
            patch("agentsre.agent.engine.ToolDispatcher") as mock_dispatcher_cls,
        ):
            mock_client = AsyncMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create = AsyncMock(
                side_effect=[tool_response, final_response]
            )
            mock_dispatcher = MagicMock()
            mock_dispatcher.execute = mock_execute
            mock_dispatcher.close = MagicMock()
            mock_dispatcher_cls.return_value = mock_dispatcher

            result = await investigate(ALERT, MINIMAL_SETTINGS, max_iterations=4)

        assert set(dispatched) == {"datadog_search_logs", "datadog_get_traces"}
        tool_result_steps = [s for s in result.steps if s.type == StepType.TOOL_RESULT]
        assert len(tool_result_steps) == 2


# ---------------------------------------------------------------------------
# investigate() — forcing text injection
# ---------------------------------------------------------------------------


class TestForcingTextInjection:
    async def test_forcing_text_added_before_final_iteration(self):
        tool_response = _make_response(
            [_tool_use_block("datadog_search_logs", {"query": "*", "service": "svc", "timeframe": "1h"})],
            stop_reason="tool_use",
        )
        final_text_response = _make_response(
            [_text_block(SAMPLE_DIAGNOSIS_TEXT)], stop_reason="end_turn"
        )

        captured_messages: list = []

        async def capture_create(**kwargs):
            captured_messages.append(kwargs["messages"][:])
            if len(captured_messages) == 1:
                return tool_response
            return final_text_response

        with (
            patch("agentsre.agent.engine.anthropic.AsyncAnthropic") as mock_anthropic,
            patch("agentsre.agent.engine.ToolDispatcher") as mock_dispatcher_cls,
        ):
            mock_client = AsyncMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create = capture_create
            mock_dispatcher = MagicMock()
            mock_dispatcher.execute = AsyncMock(
                return_value={"success": True, "data": [], "error": None}
            )
            mock_dispatcher.close = MagicMock()
            mock_dispatcher_cls.return_value = mock_dispatcher

            await investigate(ALERT, MINIMAL_SETTINGS, max_iterations=2)

        # The second Claude call receives a user message whose content
        # includes the forcing text block (iteration 1+1 == max_iter 2)
        second_call_messages = captured_messages[1]
        last_user_msg = second_call_messages[-1]
        assert last_user_msg["role"] == "user"
        content = last_user_msg["content"]
        text_blocks = [b for b in content if isinstance(b, dict) and b.get("type") == "text"]
        assert any("FINAL" in b["text"] for b in text_blocks)


# ---------------------------------------------------------------------------
# investigate() — tool failure resilience
# ---------------------------------------------------------------------------


class TestToolFailureResilience:
    async def test_tool_error_does_not_crash_loop(self):
        tool_response = _make_response(
            [_tool_use_block("datadog_search_logs", {"query": "*", "service": "svc", "timeframe": "1h"})],
            stop_reason="tool_use",
        )
        final_response = _make_response(
            [_text_block(SAMPLE_DIAGNOSIS_TEXT)], stop_reason="end_turn"
        )

        with (
            patch("agentsre.agent.engine.anthropic.AsyncAnthropic") as mock_anthropic,
            patch("agentsre.agent.engine.ToolDispatcher") as mock_dispatcher_cls,
        ):
            mock_client = AsyncMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create = AsyncMock(
                side_effect=[tool_response, final_response]
            )
            mock_dispatcher = MagicMock()
            mock_dispatcher.execute = AsyncMock(
                return_value={"success": False, "data": [], "error": "API timeout"}
            )
            mock_dispatcher.close = MagicMock()
            mock_dispatcher_cls.return_value = mock_dispatcher

            result = await investigate(ALERT, MINIMAL_SETTINGS, max_iterations=4)

        assert result.status == InvestigationStatus.COMPLETE
        result_steps = [s for s in result.steps if s.type == StepType.TOOL_RESULT]
        assert any("Error" in s.content for s in result_steps)


# ---------------------------------------------------------------------------
# investigate() — Anthropic API error
# ---------------------------------------------------------------------------


class TestInvestigateError:
    async def test_api_error_returns_error_status(self):
        with (
            patch("agentsre.agent.engine.anthropic.AsyncAnthropic") as mock_anthropic,
            patch("agentsre.agent.engine.ToolDispatcher") as mock_dispatcher_cls,
        ):
            mock_client = AsyncMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create = AsyncMock(
                side_effect=Exception("Connection refused")
            )
            mock_dispatcher = MagicMock()
            mock_dispatcher.close = MagicMock()
            mock_dispatcher_cls.return_value = mock_dispatcher

            result = await investigate(ALERT, MINIMAL_SETTINGS, max_iterations=4)

        assert result.status == InvestigationStatus.ERROR
        assert result.diagnosis is None
        assert "Connection refused" in result.error

    async def test_dispatcher_close_called_on_error(self):
        with (
            patch("agentsre.agent.engine.anthropic.AsyncAnthropic") as mock_anthropic,
            patch("agentsre.agent.engine.ToolDispatcher") as mock_dispatcher_cls,
        ):
            mock_client = AsyncMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create = AsyncMock(side_effect=RuntimeError("boom"))
            mock_dispatcher = MagicMock()
            mock_dispatcher.close = MagicMock()
            mock_dispatcher_cls.return_value = mock_dispatcher

            await investigate(ALERT, MINIMAL_SETTINGS, max_iterations=4)

        mock_dispatcher.close.assert_called_once()


# ---------------------------------------------------------------------------
# investigate() — WebSocket broadcast
# ---------------------------------------------------------------------------


class TestOnStepCallback:
    async def test_callback_invoked_per_step(self):
        mock_response = _make_response(
            [_text_block(SAMPLE_DIAGNOSIS_TEXT)], stop_reason="end_turn"
        )

        steps_received: list = []

        async def on_step(step):
            steps_received.append(step)

        with (
            patch("agentsre.agent.engine.anthropic.AsyncAnthropic") as mock_anthropic,
            patch("agentsre.agent.engine.ToolDispatcher") as mock_dispatcher_cls,
        ):
            mock_client = AsyncMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create = AsyncMock(return_value=mock_response)
            mock_dispatcher_cls.return_value = MagicMock(close=MagicMock())

            result = await investigate(ALERT, MINIMAL_SETTINGS, on_step=on_step, max_iterations=4)

        # At minimum: REASONING step + DIAGNOSIS step → 2 callbacks
        assert len(steps_received) >= 2
        step_types = [s.type for s in steps_received]
        assert StepType.REASONING in step_types
        assert StepType.DIAGNOSIS in step_types

    async def test_callback_error_does_not_crash_investigation(self):
        mock_response = _make_response(
            [_text_block(SAMPLE_DIAGNOSIS_TEXT)], stop_reason="end_turn"
        )

        async def bad_on_step(step):
            raise RuntimeError("callback exploded")

        with (
            patch("agentsre.agent.engine.anthropic.AsyncAnthropic") as mock_anthropic,
            patch("agentsre.agent.engine.ToolDispatcher") as mock_dispatcher_cls,
        ):
            mock_client = AsyncMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create = AsyncMock(return_value=mock_response)
            mock_dispatcher_cls.return_value = MagicMock(close=MagicMock())

            result = await investigate(ALERT, MINIMAL_SETTINGS, on_step=bad_on_step, max_iterations=4)

        assert result.status == InvestigationStatus.COMPLETE
