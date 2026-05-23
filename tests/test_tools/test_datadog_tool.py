"""
tests/test_tools/test_datadog_tool.py

Unit tests for agentsre/tools/datadog_tool.py.

All HTTP calls are mocked with pytest-httpx so no real Datadog credentials
or network access are needed. Tests verify correct URL construction, request
body shape, response parsing, summary statistics, and error handling.
"""

import json

import httpx
import pytest
from pytest_httpx import HTTPXMock

from agentsre.tools.datadog_tool import (
    _parse_timeframe,
    _truncate,
    get_recent_deployments,
    get_traces,
    query_metric,
    search_logs,
)

CREDS = {
    "dd_api_key": "test-api-key",
    "dd_app_key": "test-app-key",
    "dd_site": "datadoghq.com",
}

LOGS_URL = "https://api.datadoghq.com/api/v2/logs/events/search"
SPANS_URL = "https://api.datadoghq.com/api/v2/spans/events/search"


# ---------------------------------------------------------------------------
# _parse_timeframe
# ---------------------------------------------------------------------------


class TestParseTimeframe:
    @pytest.mark.parametrize(
        "timeframe, expected",
        [
            ("15m", 900),
            ("1h", 3600),
            ("6h", 21600),
            ("1d", 86400),
            ("7d", 604800),
        ],
    )
    def test_valid_formats(self, timeframe, expected):
        assert _parse_timeframe(timeframe) == expected

    def test_invalid_format_raises(self):
        with pytest.raises(ValueError, match="Unsupported timeframe"):
            _parse_timeframe("1w")

    def test_invalid_no_unit_raises(self):
        with pytest.raises(ValueError):
            _parse_timeframe("60")


# ---------------------------------------------------------------------------
# _truncate
# ---------------------------------------------------------------------------


class TestTruncate:
    def test_short_string_unchanged(self):
        text = "short message"
        assert _truncate(text, 500) == text

    def test_long_string_truncated_with_ellipsis(self):
        text = "x" * 600
        result = _truncate(text, 500)
        assert len(result) == 500
        assert result.endswith("...")

    def test_exact_length_unchanged(self):
        text = "x" * 500
        assert _truncate(text, 500) == text

    def test_custom_max_length(self):
        text = "hello world"
        result = _truncate(text, 8)
        assert result == "hello..."
        assert len(result) == 8


# ---------------------------------------------------------------------------
# search_logs
# ---------------------------------------------------------------------------


class TestSearchLogs:
    async def test_success_parses_response(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST",
            url=LOGS_URL,
            json={
                "data": [
                    {
                        "id": "abc123",
                        "type": "log",
                        "attributes": {
                            "timestamp": "2024-01-01T00:00:00Z",
                            "status": "error",
                            "message": "connection pool exhausted",
                            "attributes": {"host": "pod-1", "env": "prod"},
                        },
                    }
                ]
            },
        )

        result = await search_logs(
            query="connection pool",
            service="payment-service",
            timeframe="1h",
            **CREDS,
        )

        assert result["success"] is True
        assert len(result["data"]) == 1
        log = result["data"][0]
        assert log["status"] == "error"
        assert log["message"] == "connection pool exhausted"
        assert log["attributes"]["host"] == "pod-1"
        assert result["query_used"] == "service:payment-service connection pool"
        assert result["total_matched"] == 1

    async def test_sends_correct_request_body(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(method="POST", url=LOGS_URL, json={"data": []})

        await search_logs(
            query="status:error",
            service="auth-service",
            timeframe="6h",
            limit=10,
            **CREDS,
        )

        request = httpx_mock.get_requests()[0]
        body = json.loads(request.content)
        assert body["filter"]["query"] == "service:auth-service status:error"
        assert body["filter"]["from"] == "now-6h"
        assert body["filter"]["to"] == "now"
        assert body["page"]["limit"] == 10
        assert request.headers["DD-API-KEY"] == "test-api-key"
        assert request.headers["DD-APPLICATION-KEY"] == "test-app-key"

    async def test_empty_response_is_success(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(method="POST", url=LOGS_URL, json={"data": []})

        result = await search_logs(
            query="*", service="payment-service", timeframe="1h", **CREDS
        )

        assert result["success"] is True
        assert result["data"] == []
        assert result["error"] is None
        assert result["total_matched"] == 0

    async def test_auth_error_returns_failure(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST",
            url=LOGS_URL,
            status_code=403,
            text='{"errors": ["Forbidden"]}',
        )

        result = await search_logs(
            query="*", service="payment-service", timeframe="1h", **CREDS
        )

        assert result["success"] is False
        assert "403" in result["error"]
        assert result["data"] == []

    async def test_timeout_returns_failure(self, httpx_mock: HTTPXMock):
        httpx_mock.add_exception(
            httpx.ReadTimeout("timed out"),
            url=LOGS_URL,
        )

        result = await search_logs(
            query="*", service="payment-service", timeframe="1h", **CREDS
        )

        assert result["success"] is False
        assert "timed out" in result["error"].lower()
        assert result["data"] == []

    async def test_long_message_is_truncated(self, httpx_mock: HTTPXMock):
        long_message = "x" * 1000
        httpx_mock.add_response(
            method="POST",
            url=LOGS_URL,
            json={
                "data": [
                    {
                        "attributes": {
                            "timestamp": "2024-01-01T00:00:00Z",
                            "status": "info",
                            "message": long_message,
                            "attributes": {},
                        }
                    }
                ]
            },
        )

        result = await search_logs(
            query="*", service="payment-service", timeframe="1h", **CREDS
        )

        assert result["success"] is True
        assert len(result["data"][0]["message"]) == 500
        assert result["data"][0]["message"].endswith("...")


# ---------------------------------------------------------------------------
# get_traces
# ---------------------------------------------------------------------------


class TestGetTraces:
    async def test_includes_resource_in_query(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(method="POST", url=SPANS_URL, json={"data": []})

        await get_traces(
            service="payment-service",
            timeframe="1h",
            resource="POST /api/payments",
            **CREDS,
        )

        request = httpx_mock.get_requests()[0]
        body = json.loads(request.content)
        query = body["data"]["attributes"]["filter"]["query"]
        assert "service:payment-service" in query
        assert "status:error" in query
        assert 'resource_name:"POST /api/payments"' in query

    async def test_status_all_omits_status_filter(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(method="POST", url=SPANS_URL, json={"data": []})

        await get_traces(
            service="payment-service",
            timeframe="1h",
            status="all",
            **CREDS,
        )

        request = httpx_mock.get_requests()[0]
        body = json.loads(request.content)
        query = body["data"]["attributes"]["filter"]["query"]
        assert "status:" not in query
        assert "service:payment-service" in query

    async def test_parses_span_fields(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST",
            url=SPANS_URL,
            json={
                "data": [
                    {
                        "attributes": {
                            "resource_name": "GET /api/orders",
                            "duration": 1_500_000_000,
                            "status": "error",
                            "start": "2024-01-01T00:00:00Z",
                            "meta": {
                                "trace.id": "abc",
                                "span.id": "def",
                                "error.message": "connection refused",
                                "error.type": "PoolError",
                            },
                        }
                    }
                ]
            },
        )

        result = await get_traces(
            service="order-service", timeframe="1h", **CREDS
        )

        assert result["success"] is True
        span = result["data"][0]
        assert span["resource"] == "GET /api/orders"
        assert span["duration_ms"] == 1500.0
        assert span["error_message"] == "connection refused"
        assert span["error_type"] == "PoolError"
        assert span["trace_id"] == "abc"


# ---------------------------------------------------------------------------
# query_metric
# ---------------------------------------------------------------------------


class TestQueryMetric:
    async def test_computes_summary_stats(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            json={
                "status": "ok",
                "series": [
                    {
                        "metric": "trace.fastapi.request.duration",
                        "pointlist": [
                            [1704067200000.0, 10.0],
                            [1704067260000.0, 20.0],
                            [1704067320000.0, 30.0],
                        ],
                    }
                ],
            }
        )

        result = await query_metric(
            metric="trace.fastapi.request.duration",
            service="payment-service",
            timeframe="1h",
            **CREDS,
        )

        assert result["success"] is True
        data = result["data"]
        assert data["avg"] == 20.0
        assert data["max"] == 30.0
        assert data["min"] == 10.0
        assert data["latest"] == 30.0
        assert data["point_count"] == 3
        assert len(data["points"]) == 3
        assert data["metric"] == "trace.fastapi.request.duration"

    async def test_empty_series_returns_nulls(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(json={"status": "ok", "series": []})

        result = await query_metric(
            metric="trace.fastapi.request.duration",
            service="payment-service",
            timeframe="1h",
            **CREDS,
        )

        assert result["success"] is True
        assert result["data"]["avg"] is None
        assert result["data"]["max"] is None
        assert result["data"]["point_count"] == 0
        assert result["error"] is None

    async def test_sends_correct_query_param(self, httpx_mock: HTTPXMock):
        from urllib.parse import unquote

        httpx_mock.add_response(json={"status": "ok", "series": []})

        await query_metric(
            metric="system.cpu.user",
            service="api-gateway",
            timeframe="1h",
            **CREDS,
        )

        request = httpx_mock.get_requests()[0]
        decoded_url = unquote(str(request.url))
        assert "avg:system.cpu.user{service:api-gateway}" in decoded_url
        assert "/api/v1/query" in decoded_url


# ---------------------------------------------------------------------------
# get_recent_deployments
# ---------------------------------------------------------------------------


class TestGetRecentDeployments:
    async def test_returns_parsed_deployments(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            json={
                "events": [
                    {
                        "date_happened": 1704067200,
                        "title": "Deploy payment-service v1.2.3",
                        "text": "Deployed to production",
                        "tags": ["service:payment-service", "env:prod"],
                        "source_type_name": "github",
                    }
                ]
            }
        )

        result = await get_recent_deployments(service="payment-service", **CREDS)

        assert result["success"] is True
        assert len(result["data"]) == 1
        deploy = result["data"][0]
        assert deploy["title"] == "Deploy payment-service v1.2.3"
        assert deploy["source"] == "github"
        assert "service:payment-service" in deploy["tags"]
        assert deploy["text"] == "Deployed to production"

    async def test_falls_back_when_primary_empty(self, httpx_mock: HTTPXMock):
        # Primary returns no events
        httpx_mock.add_response(json={"events": []})
        # Fallback also returns no events
        httpx_mock.add_response(json={"events": []})

        result = await get_recent_deployments(service="payment-service", **CREDS)

        assert result["success"] is True
        assert result["data"] == []
        assert result["error"] is None
        # Fallback was attempted
        assert len(httpx_mock.get_requests()) == 2

    async def test_skips_fallback_when_primary_has_data(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            json={
                "events": [
                    {
                        "date_happened": 1704067200,
                        "title": "Deploy v1.0",
                        "text": "",
                        "tags": [],
                        "source_type_name": "jenkins",
                    }
                ]
            }
        )

        result = await get_recent_deployments(service="payment-service", **CREDS)

        assert result["success"] is True
        assert len(result["data"]) == 1
        # Only one request made -- no fallback
        assert len(httpx_mock.get_requests()) == 1

    async def test_http_error_returns_failure(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            status_code=401,
            text='{"errors": ["Unauthorized"]}',
        )

        result = await get_recent_deployments(service="payment-service", **CREDS)

        assert result["success"] is False
        assert "401" in result["error"]
        assert result["data"] == []
