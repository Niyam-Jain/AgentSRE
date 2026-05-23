"""
agentsre/tools/datadog_tool.py

Datadog API wrapper for the AgentSRE investigation engine.

Functions:
  search_logs            -- Logs v2: full-text search for service log events
  get_traces             -- Spans v2: APM trace/error search
  query_metric           -- Metrics v1: timeseries query with summary stats
  get_recent_deployments -- Events v1: deployment event history
  init_llm_observability -- Configure Datadog LLM Observability (agentless)

All tool functions:
  - Accept explicit API credentials (no global state, safe to test in isolation).
  - Use httpx.AsyncClient for non-blocking HTTP calls.
  - Return {"success": bool, "data": ..., "error": str | None}.
  - Truncate verbose API payloads to stay within LLM context limits.
  - Return {"success": False, "error": "..."} on any failure so the agent
    can reason about the error rather than receiving an exception.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone

import httpx

logger = logging.getLogger(__name__)

_TIMEFRAME_RE = re.compile(r"^(\d+)(m|h|d)$")
_MULTIPLIERS = {"m": 60, "h": 3600, "d": 86400}


# ---------------------------------------------------------------------------
# Shared utilities
# ---------------------------------------------------------------------------


def _parse_timeframe(timeframe: str) -> int:
    """Convert '15m', '1h', '6h', '1d', '7d' to seconds."""
    match = _TIMEFRAME_RE.match(timeframe.strip())
    if not match:
        raise ValueError(
            f"Unsupported timeframe format: {timeframe!r}. Use Nm, Nh, or Nd."
        )
    return int(match.group(1)) * _MULTIPLIERS[match.group(2)]


def _build_headers(dd_api_key: str, dd_app_key: str) -> dict:
    """Build Datadog API request headers."""
    return {
        "DD-API-KEY": dd_api_key,
        "DD-APPLICATION-KEY": dd_app_key,
        "Content-Type": "application/json",
    }


def _truncate(text: str, max_length: int = 500) -> str:
    """Truncate text to max_length characters."""
    if len(text) <= max_length:
        return text
    return text[: max_length - 3] + "..."


def _ts_to_iso(unix_ms: float) -> str:
    """Convert a Unix millisecond timestamp to an ISO 8601 string."""
    return datetime.fromtimestamp(unix_ms / 1000, tz=timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Tool: search_logs
# ---------------------------------------------------------------------------


async def search_logs(
    query: str,
    service: str,
    timeframe: str,
    dd_api_key: str,
    dd_app_key: str,
    dd_site: str = "datadoghq.com",
    limit: int = 20,
) -> dict:
    """
    Search Datadog logs matching a query for a specific service.

    Args:
        query: Datadog log search query (e.g., "connection pool exhausted").
               The service filter is added automatically -- do not include
               'service:...' in the query string.
        service: Service name to filter by (e.g., "payment-service").
        timeframe: How far back to search: "15m", "1h", "6h", "1d", "7d".
        dd_api_key: Datadog API key.
        dd_app_key: Datadog Application key.
        dd_site: Datadog site (e.g., "datadoghq.com", "us5.datadoghq.com").
        limit: Maximum number of log entries to return (capped at 1000).

    Returns:
        dict with keys:
            success (bool): Whether the query succeeded.
            data (list[dict]): Log entries with timestamp, status, message,
                               and key attributes (host, env, version).
            error (str | None): Error message if success is False.
            query_used (str): The full query sent to Datadog.
            total_matched (int): Number of logs returned.
    """
    url = f"https://api.{dd_site}/api/v2/logs/events/search"
    full_query = f"service:{service} {query}".strip()
    body = {
        "filter": {
            "query": full_query,
            "from": f"now-{timeframe}",
            "to": "now",
        },
        "sort": "-timestamp",
        "page": {"limit": min(limit, 1000)},
    }

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                url, headers=_build_headers(dd_api_key, dd_app_key), json=body
            )
            response.raise_for_status()
            result = response.json()
    except httpx.TimeoutException:
        return {
            "success": False,
            "error": "Datadog Logs API timed out after 30s",
            "data": [],
            "query_used": full_query,
            "total_matched": 0,
        }
    except httpx.HTTPStatusError as e:
        return {
            "success": False,
            "error": f"Datadog Logs API returned {e.response.status_code}: {_truncate(e.response.text, 200)}",
            "data": [],
            "query_used": full_query,
            "total_matched": 0,
        }
    except Exception as e:
        return {
            "success": False,
            "error": f"Unexpected error querying Datadog logs: {e}",
            "data": [],
            "query_used": full_query,
            "total_matched": 0,
        }

    logs = []
    for event in result.get("data", []):
        attrs = event.get("attributes", {})
        logs.append(
            {
                "timestamp": attrs.get("timestamp", ""),
                "status": attrs.get("status", ""),
                "message": _truncate(str(attrs.get("message", "")), 500),
                "attributes": {
                    k: v
                    for k, v in attrs.get("attributes", {}).items()
                    if k in ("host", "service", "env", "version")
                },
            }
        )

    return {
        "success": True,
        "data": logs,
        "error": None,
        "query_used": full_query,
        "total_matched": len(logs),
    }


# ---------------------------------------------------------------------------
# Tool: get_traces
# ---------------------------------------------------------------------------


async def get_traces(
    service: str,
    timeframe: str,
    dd_api_key: str,
    dd_app_key: str,
    dd_site: str = "datadoghq.com",
    resource: str | None = None,
    status: str = "error",
    limit: int = 10,
) -> dict:
    """
    Get APM traces for a service, optionally filtered by resource and status.

    Args:
        service: Service name (e.g., "payment-service").
        timeframe: How far back to search (e.g., "1h", "6h").
        dd_api_key: Datadog API key.
        dd_app_key: Datadog Application key.
        dd_site: Datadog site.
        resource: Optional resource name filter (e.g., "POST /api/payments").
        status: Trace status filter -- "error", "ok", or "all". Default "error".
        limit: Max number of traces to return.

    Returns:
        dict with keys:
            success (bool)
            data (list[dict]): Traces with trace_id, span_id, resource,
                duration_ms, status, error_message, error_type, start_time, meta.
            error (str | None)
    """
    url = f"https://api.{dd_site}/api/v2/spans/events/search"

    query_parts = [f"service:{service}"]
    if status != "all":
        query_parts.append(f"status:{status}")
    if resource:
        query_parts.append(f'resource_name:"{resource}"')
    full_query = " ".join(query_parts)

    body = {
        "data": {
            "attributes": {
                "filter": {
                    "query": full_query,
                    "from": f"now-{timeframe}",
                    "to": "now",
                },
                "sort": "-timestamp",
                "page": {"limit": min(limit, 1000)},
            },
            "type": "search_request",
        }
    }

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                url, headers=_build_headers(dd_api_key, dd_app_key), json=body
            )
            response.raise_for_status()
            result = response.json()
    except httpx.TimeoutException:
        return {
            "success": False,
            "error": "Datadog Spans API timed out after 30s",
            "data": [],
        }
    except httpx.HTTPStatusError as e:
        return {
            "success": False,
            "error": f"Datadog Spans API returned {e.response.status_code}: {_truncate(e.response.text, 200)}",
            "data": [],
        }
    except Exception as e:
        return {
            "success": False,
            "error": f"Unexpected error querying Datadog spans: {e}",
            "data": [],
        }

    traces = []
    for event in result.get("data", []):
        attrs = event.get("attributes", {})
        meta = attrs.get("meta", {})
        duration_ns = attrs.get("duration", 0)
        error_msg = meta.get("error.message", "") or ""
        traces.append(
            {
                "trace_id": meta.get("trace.id", ""),
                "span_id": meta.get("span.id", ""),
                "resource": attrs.get("resource_name", ""),
                "duration_ms": round(duration_ns / 1_000_000, 3),
                "status": attrs.get("status", ""),
                "error_message": _truncate(error_msg, 500) if error_msg else None,
                "error_type": meta.get("error.type") or None,
                "start_time": attrs.get("start", ""),
                "meta": {
                    k: v
                    for k, v in meta.items()
                    if k
                    not in ("error.message", "error.type", "trace.id", "span.id")
                },
            }
        )

    return {"success": True, "data": traces, "error": None}


# ---------------------------------------------------------------------------
# Tool: query_metric
# ---------------------------------------------------------------------------


async def query_metric(
    metric: str,
    service: str,
    timeframe: str,
    dd_api_key: str,
    dd_app_key: str,
    dd_site: str = "datadoghq.com",
) -> dict:
    """
    Query a Datadog metric timeseries for a specific service.

    Args:
        metric: Metric name (e.g., "trace.fastapi.request.duration.by.service.99p").
        service: Service name for the tag filter.
        timeframe: How far back to query (e.g., "1h", "6h", "1d").
        dd_api_key: Datadog API key.
        dd_app_key: Datadog Application key.
        dd_site: Datadog site.

    Returns:
        dict with keys:
            success (bool)
            data (dict): metric, points (list), avg, max, min, latest, point_count.
            error (str | None)
    """
    url = f"https://api.{dd_site}/api/v1/query"
    now = int(time.time())
    start = now - _parse_timeframe(timeframe)
    params = {
        "from": start,
        "to": now,
        "query": f"avg:{metric}{{service:{service}}}",
    }

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                url, headers=_build_headers(dd_api_key, dd_app_key), params=params
            )
            response.raise_for_status()
            result = response.json()
    except httpx.TimeoutException:
        return {
            "success": False,
            "error": "Datadog Metrics API timed out after 30s",
            "data": {},
        }
    except httpx.HTTPStatusError as e:
        return {
            "success": False,
            "error": f"Datadog Metrics API returned {e.response.status_code}: {_truncate(e.response.text, 200)}",
            "data": {},
        }
    except Exception as e:
        return {
            "success": False,
            "error": f"Unexpected error querying Datadog metrics: {e}",
            "data": {},
        }

    series = result.get("series", [])
    empty_data = {
        "metric": metric,
        "points": [],
        "avg": None,
        "max": None,
        "min": None,
        "latest": None,
        "point_count": 0,
    }
    if not series:
        return {"success": True, "data": empty_data, "error": None}

    pointlist = series[0].get("pointlist", [])
    values = [pt[1] for pt in pointlist if pt[1] is not None]
    points = [
        {"timestamp": _ts_to_iso(pt[0]), "value": pt[1]}
        for pt in pointlist
        if pt[1] is not None
    ]

    return {
        "success": True,
        "data": {
            "metric": metric,
            "points": points,
            "avg": round(sum(values) / len(values), 4) if values else None,
            "max": round(max(values), 4) if values else None,
            "min": round(min(values), 4) if values else None,
            "latest": round(values[-1], 4) if values else None,
            "point_count": len(points),
        },
        "error": None,
    }


# ---------------------------------------------------------------------------
# Tool: get_recent_deployments
# ---------------------------------------------------------------------------


async def get_recent_deployments(
    service: str,
    dd_api_key: str,
    dd_app_key: str,
    dd_site: str = "datadoghq.com",
    timeframe: str = "7d",
    limit: int = 10,
) -> dict:
    """
    Get recent deployment events for a service from Datadog.

    Primary search uses the Events v1 API with common deployment sources.
    Falls back to a broader tag-based search if the primary returns nothing.

    Args:
        service: Service name to filter deployments for.
        dd_api_key: Datadog API key.
        dd_app_key: Datadog Application key.
        dd_site: Datadog site.
        timeframe: How far back to search (default "7d").
        limit: Max number of deployment events to return.

    Returns:
        dict with keys:
            success (bool)
            data (list[dict]): Deployment events with timestamp, title, text,
                               tags, source.
            error (str | None)
    """
    url = f"https://api.{dd_site}/api/v1/events"
    now = int(time.time())
    start = now - _parse_timeframe(timeframe)
    headers = _build_headers(dd_api_key, dd_app_key)

    primary_params = {
        "start": start,
        "end": now,
        "tags": f"service:{service}",
        "sources": "deployment,deploy,github,jenkins,circleci",
        "unaggregated": "true",
    }

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, headers=headers, params=primary_params)
            response.raise_for_status()
            events = response.json().get("events") or []

            if not events:
                fallback_params = {
                    "start": start,
                    "end": now,
                    "tags": f"service:{service},deployment",
                    "unaggregated": "true",
                }
                fb = await client.get(url, headers=headers, params=fallback_params)
                fb.raise_for_status()
                events = fb.json().get("events") or []
    except httpx.TimeoutException:
        return {
            "success": False,
            "error": "Datadog Events API timed out after 30s",
            "data": [],
        }
    except httpx.HTTPStatusError as e:
        return {
            "success": False,
            "error": f"Datadog Events API returned {e.response.status_code}: {_truncate(e.response.text, 200)}",
            "data": [],
        }
    except Exception as e:
        return {
            "success": False,
            "error": f"Unexpected error querying Datadog events: {e}",
            "data": [],
        }

    deployments = []
    for ev in events[:limit]:
        deployments.append(
            {
                "timestamp": datetime.fromtimestamp(
                    ev.get("date_happened", 0), tz=timezone.utc
                ).isoformat(),
                "title": ev.get("title", ""),
                "text": _truncate(ev.get("text", ""), 500),
                "tags": ev.get("tags", []),
                "source": ev.get("source_type_name", ev.get("source", "")),
            }
        )

    return {"success": True, "data": deployments, "error": None}


# ---------------------------------------------------------------------------
# LLM Observability initializer
# ---------------------------------------------------------------------------


def init_llm_observability(
    dd_api_key: str,
    dd_site: str = "datadoghq.com",
    ml_app: str = "agentsre",
) -> None:
    """
    Initialize Datadog LLM Observability for tracing agent operations.

    Uses agentless mode -- no local Datadog Agent required. Env vars must be
    set before importing ddtrace.llmobs because ddtrace reads them at import
    time. If initialization fails, a warning is logged and the app continues.

    Args:
        dd_api_key: Datadog API key.
        dd_site: Datadog site (e.g., "datadoghq.com").
        ml_app: ML application name shown in the LLM Observability UI.
    """
    import os

    os.environ["DD_API_KEY"] = dd_api_key
    os.environ["DD_SITE"] = dd_site
    os.environ["DD_LLMOBS_ML_APP"] = ml_app
    os.environ["DD_LLMOBS_ENABLED"] = "1"
    os.environ["DD_LLMOBS_AGENTLESS_ENABLED"] = "1"

    try:
        from ddtrace.llmobs import LLMObs

        LLMObs.enable(ml_app=ml_app, agentless_enabled=True)
        logger.info(
            "Datadog LLM Observability initialized: app=%r site=%r", ml_app, dd_site
        )
    except Exception as exc:
        logger.warning(
            "LLM Observability init failed (continuing without tracing): %s", exc
        )
