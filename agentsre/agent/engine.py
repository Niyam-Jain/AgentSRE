"""
agentsre/agent/engine.py

Core ReAct agent loop. Receives an alert payload, runs an iterative
reason-act-observe cycle using Claude as the reasoning LLM and 9 external
tools (Datadog, ClickHouse, Nimble), and produces a root cause diagnosis.

Loop per iteration:
  1. Call Claude with conversation history (and tool definitions unless final).
  2. Record any reasoning text as REASONING steps.
  3. If stop_reason == "end_turn" or final iteration → parse diagnosis, return.
  4. Execute all requested tool_use blocks in parallel via asyncio.gather.
  5. Append tool results to the conversation and continue.

On the penultimate iteration, a forcing text block is added to the tool
results user message so Claude knows the next call is its last chance.
On the final iteration, tool definitions are omitted entirely to guarantee
a text-only response.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import logging
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import anthropic

from agentsre.agent.dispatcher import ToolDispatcher
from agentsre.agent.prompts import SYSTEM_PROMPT, TOOL_DEFINITIONS, format_alert_prompt
from agentsre.config import Settings

logger = logging.getLogger(__name__)

# ddtrace is optional — import gracefully so the agent runs without APM configured
try:
    from ddtrace import tracer as _dd_tracer
    _DD_AVAILABLE = True
except Exception:
    _dd_tracer = None  # type: ignore[assignment]
    _DD_AVAILABLE = False

_FINAL_FORCING_TEXT = (
    "IMPORTANT: This is your FINAL iteration. You must now provide your complete "
    "ROOT CAUSE diagnosis based on all evidence gathered so far. "
    "Write the diagnosis in the exact format specified."
)


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


class StepType(str, Enum):
    REASONING = "reasoning"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    DIAGNOSIS = "diagnosis"


class InvestigationStatus(str, Enum):
    RUNNING = "running"
    COMPLETE = "complete"
    ERROR = "error"


@dataclass
class InvestigationStep:
    type: StepType
    content: str
    tool_name: str | None = None
    tool_input: dict | None = None
    duration_ms: float | None = None
    timestamp: datetime.datetime = field(
        default_factory=lambda: datetime.datetime.now(datetime.timezone.utc)
    )


@dataclass
class Diagnosis:
    root_cause: str
    confidence: str
    evidence: list[str]
    recommended_fix: list[str]
    similar_incidents: list[str]
    raw_text: str


@dataclass
class Investigation:
    id: str
    alert: dict
    status: InvestigationStatus = InvestigationStatus.RUNNING
    steps: list[InvestigationStep] = field(default_factory=list)
    diagnosis: Diagnosis | None = None
    iterations_used: int = 0
    error: str | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_diagnosis(text: str) -> Diagnosis:
    """Extract structured fields from Claude's final diagnosis text."""

    def _section(heading: str) -> str:
        """Return the text block under a heading, stopping at the next blank+heading or EOF."""
        m = re.search(
            rf"^{heading}:\s*\n(.*?)(?=\n\n[A-Z]|\Z)",
            text,
            re.IGNORECASE | re.MULTILINE | re.DOTALL,
        )
        return m.group(1).strip() if m else ""

    def _bullet_items(block: str) -> list[str]:
        items = []
        for line in block.splitlines():
            line = re.sub(r"^[-*•\d]+[.)]\s*", "", line).strip()
            if line:
                items.append(line)
        return items

    root_cause_m = re.search(r"ROOT CAUSE:\s*(.+?)(?:\n|$)", text, re.IGNORECASE)
    root_cause = root_cause_m.group(1).strip() if root_cause_m else "Unable to determine root cause"

    conf_m = re.search(r"CONFIDENCE:\s*(\w+)", text, re.IGNORECASE)
    confidence = conf_m.group(1).lower() if conf_m else "low"

    evidence = _bullet_items(_section("EVIDENCE"))
    recommended_fix = _bullet_items(_section("RECOMMENDED FIX"))

    si_block = _section("SIMILAR PAST INCIDENTS")
    if not si_block or "none found" in si_block.lower():
        similar_incidents: list[str] = []
    else:
        similar_incidents = []
        for line in si_block.splitlines():
            line = re.sub(r"^[-*•]\s*", "", line).strip()
            if line:
                similar_incidents.append(line)

    return Diagnosis(
        root_cause=root_cause,
        confidence=confidence,
        evidence=evidence,
        recommended_fix=recommended_fix,
        similar_incidents=similar_incidents,
        raw_text=text,
    )


def _summarize_tool_result(tool_name: str, result: dict) -> str:
    """One-line summary of a tool result for the step timeline."""
    if not result.get("success"):
        return f"[{tool_name}] Error: {result.get('error', 'unknown')}"
    data = result.get("data")
    if isinstance(data, list):
        return f"[{tool_name}] {len(data)} result(s) returned"
    if isinstance(data, dict):
        count = data.get("point_count")
        if count is not None:
            return f"[{tool_name}] Metric: {count} data points"
        return f"[{tool_name}] Result received"
    if data is None:
        return f"[{tool_name}] No data found"
    return f"[{tool_name}] Result received"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def investigate(
    alert: dict,
    settings: Settings,
    on_step: Callable[[InvestigationStep], Any] | None = None,
    investigation_id: str | None = None,
    max_iterations: int | None = None,
) -> Investigation:
    """
    Run a ReAct investigation loop for the given alert.

    Args:
        alert: Alert payload with keys: service, metric, value, threshold, timestamp.
        settings: Application settings (API keys, model, etc.).
        on_step: Optional async callback invoked with each InvestigationStep as it occurs.
        investigation_id: Use this ID for the returned Investigation (generated if None).
        max_iterations: Override settings.max_agent_iterations if provided.

    Returns:
        Investigation with a Diagnosis on success, or error details on failure.
    """
    inv_id = investigation_id or str(uuid.uuid4())
    max_iter = max_iterations if max_iterations is not None else settings.max_agent_iterations
    steps: list[InvestigationStep] = []
    iteration = 0
    _final_diagnosis: Diagnosis | None = None  # captured before each complete-status return

    # ── Root trace span (best-effort) ──────────────────────────────────────
    _root_span = None
    if _DD_AVAILABLE:
        try:
            _root_span = _dd_tracer.start_span("agentsre.investigation", service="agentsre")
            _root_span.set_tag("alert.service", alert.get("service", "unknown"))
            _root_span.set_tag("alert.metric", alert.get("metric", "unknown"))
            _root_span.set_tag("investigation.id", inv_id)
        except Exception as _span_exc:
            logger.debug("ddtrace root span init skipped: %s", _span_exc)
            _root_span = None

    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    dispatcher = ToolDispatcher(settings)

    async def _notify(step: InvestigationStep) -> None:
        if on_step is not None:
            try:
                await on_step(step)
            except Exception as cb_exc:
                logger.warning("on_step callback raised: %s", cb_exc)

    messages: list[dict] = [
        {"role": "user", "content": format_alert_prompt(alert, 1, max_iter)}
    ]

    try:
        for iteration in range(1, max_iter + 1):
            is_final = iteration == max_iter

            # Use Haiku for intermediate iterations (3-5x faster/cheaper);
            # switch to the full model only for the final synthesis.
            active_model = settings.claude_model if is_final else settings.claude_fast_model
            kwargs: dict[str, Any] = {
                "model": active_model,
                "max_tokens": 4096,
                "system": SYSTEM_PROMPT,
                "messages": messages,
            }
            if not is_final:
                kwargs["tools"] = TOOL_DEFINITIONS

            response = await client.messages.create(**kwargs)

            text_blocks = [b for b in response.content if b.type == "text"]
            tool_use_blocks = [b for b in response.content if b.type == "tool_use"]

            # Record reasoning text
            reasoning_text = "\n".join(b.text for b in text_blocks).strip()
            if reasoning_text:
                reason_step = InvestigationStep(
                    type=StepType.REASONING, content=reasoning_text
                )
                steps.append(reason_step)
                await _notify(reason_step)

            # Done: either Claude said so or we're on the last iteration
            if response.stop_reason == "end_turn" or is_final:
                diag_text = reasoning_text or "Investigation complete. Insufficient data for diagnosis."
                diagnosis = _parse_diagnosis(diag_text)
                diag_step = InvestigationStep(
                    type=StepType.DIAGNOSIS, content=diagnosis.root_cause
                )
                steps.append(diag_step)
                await _notify(diag_step)
                _final_diagnosis = diagnosis
                return Investigation(
                    id=inv_id,
                    alert=alert,
                    status=InvestigationStatus.COMPLETE,
                    steps=steps,
                    diagnosis=diagnosis,
                    iterations_used=iteration,
                    error=None,
                )

            # No tool_use blocks despite stop_reason == "tool_use" is unexpected;
            # treat as done.
            if not tool_use_blocks:
                diagnosis = _parse_diagnosis(reasoning_text)
                _final_diagnosis = diagnosis
                return Investigation(
                    id=inv_id,
                    alert=alert,
                    status=InvestigationStatus.COMPLETE,
                    steps=steps,
                    diagnosis=diagnosis,
                    iterations_used=iteration,
                    error=None,
                )

            # Record tool call steps
            for block in tool_use_blocks:
                call_step = InvestigationStep(
                    type=StepType.TOOL_CALL,
                    content=json.dumps(block.input, default=str),
                    tool_name=block.name,
                    tool_input=dict(block.input),
                )
                steps.append(call_step)
                await _notify(call_step)

            # Append assistant turn to conversation
            messages.append({"role": "assistant", "content": list(response.content)})

            # Execute all tools concurrently
            t0 = time.monotonic()
            results = await asyncio.gather(
                *[dispatcher.execute(b.name, b.input) for b in tool_use_blocks]
            )
            elapsed_ms = (time.monotonic() - t0) * 1000

            # Build user message with tool results
            tool_result_blocks: list[dict] = []
            for block, result in zip(tool_use_blocks, results):
                result_str = json.dumps(result, default=str)[:5000]
                tool_result_blocks.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result_str,
                    }
                )
                result_step = InvestigationStep(
                    type=StepType.TOOL_RESULT,
                    content=_summarize_tool_result(block.name, result),
                    tool_name=block.name,
                    duration_ms=elapsed_ms / len(tool_use_blocks),
                )
                steps.append(result_step)
                await _notify(result_step)

            # Warn Claude if the next iteration is its last
            if iteration + 1 == max_iter:
                tool_result_blocks.append({"type": "text", "text": _FINAL_FORCING_TEXT})

            messages.append({"role": "user", "content": tool_result_blocks})

    except Exception as exc:
        logger.error("Investigation failed at iteration %d: %s", iteration, exc, exc_info=True)
        return Investigation(
            id=inv_id,
            alert=alert,
            status=InvestigationStatus.ERROR,
            steps=steps,
            diagnosis=None,
            iterations_used=iteration,
            error=str(exc),
        )
    finally:
        dispatcher.close()
        if _root_span is not None:
            try:
                tool_call_count = sum(1 for s in steps if s.type == StepType.TOOL_CALL)
                _root_span.set_metric("investigation.iterations", iteration)
                _root_span.set_metric("investigation.tool_calls", tool_call_count)
                if _final_diagnosis is not None:
                    _root_span.set_tag("diagnosis.confidence", _final_diagnosis.confidence)
                    _root_span.set_tag("diagnosis.root_cause_preview", _final_diagnosis.root_cause[:100])
                _root_span.set_tag("investigation.status", "complete" if _final_diagnosis else "error")
            except Exception as _tag_exc:
                logger.debug("ddtrace span tagging failed: %s", _tag_exc)
            finally:
                try:
                    _root_span.finish()
                except Exception:
                    pass

    # Should not be reached (loop always returns or raises), but satisfies type checkers.
    return Investigation(
        id=inv_id,
        alert=alert,
        status=InvestigationStatus.ERROR,
        steps=steps,
        diagnosis=None,
        iterations_used=iteration,
        error="Investigation loop exited unexpectedly",
    )
