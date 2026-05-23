"""
agentsre/agent/dispatcher.py

Maps tool call names from Claude's response to actual tool functions.

When Claude requests a tool_use block, the dispatcher routes to the
corresponding async tool function and returns a standardized response:
    {"success": bool, "data": ..., "error": str | None}

Handles lazy ClickHouse client initialization and error wrapping so
individual tool failures never crash the agent loop.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from agentsre.config import Settings
from agentsre.tools import clickhouse_tool, datadog_tool, nimble_tool

logger = logging.getLogger(__name__)

# LLMObs is optional — ddtrace may not be installed or initialized in all environments
try:
    from ddtrace.llmobs import LLMObs as _LLMObs
    _LLMOBS_AVAILABLE = True
except Exception:  # ImportError or AttributeError if ddtrace is partially installed
    _LLMObs = None  # type: ignore[assignment]
    _LLMOBS_AVAILABLE = False

_KNOWN_TOOLS = {
    "datadog_search_logs",
    "datadog_get_traces",
    "datadog_query_metric",
    "datadog_get_deployments",
    "clickhouse_search_incidents",
    "clickhouse_get_runbook",
    "nimble_github_issues",
    "nimble_changelog",
    "nimble_stackoverflow",
}


class ToolDispatcher:
    """Routes Claude tool_use requests to the correct async tool function."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._clickhouse_client: Any = None

    @property
    def clickhouse_client(self) -> Any:
        if self._clickhouse_client is None:
            self._clickhouse_client = clickhouse_tool.get_clickhouse_client(
                host=self.settings.clickhouse_host,
                port=self.settings.clickhouse_port,
                username=self.settings.clickhouse_user,
                password=self.settings.clickhouse_password,
                database=self.settings.clickhouse_database,
                secure=self.settings.clickhouse_secure,
            )
        return self._clickhouse_client

    async def execute(self, tool_name: str, tool_input: dict) -> dict:
        """
        Execute a named tool with the given input.

        Returns a dict with success/data/error keys. Tool errors are caught
        and returned as {"success": False, "data": [], "error": "..."} so
        the agent loop can continue rather than crash.

        Emits an LLMObs tool span when ddtrace is initialized; silently
        skips tracing otherwise so the fallback path is always available.
        """
        if tool_name not in _KNOWN_TOOLS:
            return {
                "success": False,
                "data": [],
                "error": f"Unknown tool: {tool_name!r}",
            }

        # ── Enter LLMObs span (best-effort) ───────────────────────────────
        _span_ctx = None
        _span = None
        if _LLMOBS_AVAILABLE:
            try:
                _span_ctx = _LLMObs.tool(name=tool_name)
                _span = _span_ctx.__enter__()
                _span.set_tag("tool.input", json.dumps(tool_input, default=str)[:500])
            except Exception as span_exc:
                logger.debug("LLMObs span init skipped: %s", span_exc)
                _span_ctx = None
                _span = None

        # ── Dispatch ───────────────────────────────────────────────────────
        try:
            result = await self._dispatch(tool_name, tool_input)
        except Exception as exc:
            logger.error("Tool %r raised an unexpected error: %s", tool_name, exc)
            result = {"success": False, "data": [], "error": f"Tool execution error: {exc}"}

        # ── Close LLMObs span (best-effort) ───────────────────────────────
        if _span_ctx is not None:
            try:
                _span.set_tag("tool.success", result.get("success", False))
                if not result.get("success"):
                    _span.set_tag("tool.error", result.get("error", "unknown"))
                _span_ctx.__exit__(None, None, None)
            except Exception as span_exc:
                logger.debug("LLMObs span exit failed: %s", span_exc)
                try:
                    _span_ctx.__exit__(None, None, None)
                except Exception:
                    pass

        return result

    async def _dispatch(self, tool_name: str, tool_input: dict) -> dict:
        s = self.settings

        # ---- Datadog tools ------------------------------------------------
        if tool_name == "datadog_search_logs":
            return await datadog_tool.search_logs(
                query=tool_input["query"],
                service=tool_input["service"],
                timeframe=tool_input["timeframe"],
                dd_api_key=s.dd_api_key,
                dd_app_key=s.dd_app_key,
                dd_site=s.dd_site,
            )

        if tool_name == "datadog_get_traces":
            return await datadog_tool.get_traces(
                service=tool_input["service"],
                timeframe=tool_input["timeframe"],
                dd_api_key=s.dd_api_key,
                dd_app_key=s.dd_app_key,
                dd_site=s.dd_site,
                resource=tool_input.get("resource"),
                status=tool_input.get("status", "error"),
            )

        if tool_name == "datadog_query_metric":
            return await datadog_tool.query_metric(
                metric=tool_input["metric"],
                service=tool_input["service"],
                timeframe=tool_input["timeframe"],
                dd_api_key=s.dd_api_key,
                dd_app_key=s.dd_app_key,
                dd_site=s.dd_site,
            )

        if tool_name == "datadog_get_deployments":
            return await datadog_tool.get_recent_deployments(
                service=tool_input["service"],
                dd_api_key=s.dd_api_key,
                dd_app_key=s.dd_app_key,
                dd_site=s.dd_site,
                timeframe=tool_input.get("timeframe", "7d"),
            )

        # ---- ClickHouse tools ---------------------------------------------
        if tool_name == "clickhouse_search_incidents":
            raw = await clickhouse_tool.search_similar_incidents(
                description=tool_input["description"],
                client=self.clickhouse_client,
                api_key=s.openai_api_key,
                database=s.clickhouse_database,
                limit=tool_input.get("limit", 5),
                model=s.embedding_model,
            )
            # search_similar_incidents returns list[dict]; normalize to standard shape
            has_error = raw and isinstance(raw[0], dict) and "error" in raw[0]
            if has_error:
                return {"success": False, "data": [], "error": raw[0]["error"]}
            return {"success": True, "data": raw, "error": None}

        if tool_name == "clickhouse_get_runbook":
            raw = await clickhouse_tool.get_runbook(
                incident_id=tool_input["incident_id"],
                client=self.clickhouse_client,
                database=s.clickhouse_database,
            )
            if raw is None:
                return {"success": True, "data": None, "error": None}
            if "error" in raw:
                return {"success": False, "data": None, "error": raw["error"]}
            return {"success": True, "data": raw, "error": None}

        # ---- Nimble tools -------------------------------------------------
        if tool_name == "nimble_github_issues":
            return await nimble_tool.scrape_github_issues(
                repo=tool_input["repo"],
                search_query=tool_input["search_query"],
                nimble_api_key=s.nimble_api_key,
                nimble_base_url=s.nimble_base_url,
            )

        if tool_name == "nimble_changelog":
            return await nimble_tool.scrape_changelog(
                repo_or_url=tool_input["repo_or_url"],
                nimble_api_key=s.nimble_api_key,
                nimble_base_url=s.nimble_base_url,
            )

        if tool_name == "nimble_stackoverflow":
            return await nimble_tool.search_stackoverflow(
                query=tool_input["query"],
                nimble_api_key=s.nimble_api_key,
                nimble_base_url=s.nimble_base_url,
            )

        # Should never reach here due to _KNOWN_TOOLS guard in execute()
        raise ValueError(f"Unhandled tool: {tool_name!r}")

    def close(self) -> None:
        """Close the ClickHouse client if it was opened."""
        if self._clickhouse_client is not None:
            try:
                self._clickhouse_client.close()
            except Exception:
                pass
            self._clickhouse_client = None
