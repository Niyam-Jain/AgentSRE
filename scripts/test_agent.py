"""
scripts/test_agent.py

Standalone end-to-end test of the AgentSRE investigation engine.

Fires a hardcoded alert payload at the full agent stack — real Anthropic API,
real Datadog/ClickHouse/Nimble calls — and prints each step of the ReAct loop
as it happens so you can watch the agent reason in real time.

Requires valid API keys in .env. Not a unit test.

Usage:
    python scripts/test_agent.py
    # or
    make test-agent
"""

import asyncio
import sys
import textwrap

from dotenv import load_dotenv

sys.path.insert(0, ".")
load_dotenv()

from agentsre.agent.engine import InvestigationStatus, StepType, investigate
from agentsre.config import Settings

# ---------------------------------------------------------------------------
# Sample alert payloads — pick one to exercise different code paths
# ---------------------------------------------------------------------------

ALERTS = {
    "latency": {
        "service": "payment-service",
        "metric": "trace.fastapi.request.duration.by.service.99p",
        "value": "5200ms",
        "threshold": "1000ms",
        "timestamp": "2024-01-15T14:32:00Z",
    },
    "error_rate": {
        "service": "auth-service",
        "metric": "http.server.error_rate",
        "value": "18.4%",
        "threshold": "5%",
        "timestamp": "2024-01-15T14:32:00Z",
    },
    "cpu": {
        "service": "order-service",
        "metric": "system.cpu.user",
        "value": "94%",
        "threshold": "80%",
        "timestamp": "2024-01-15T14:32:00Z",
    },
}

_STEP_ICONS = {
    StepType.REASONING: "🧠",
    StepType.TOOL_CALL: "🔧",
    StepType.TOOL_RESULT: "📊",
    StepType.DIAGNOSIS: "✅",
}

_SEP = "─" * 72


def _print_step_header(step_type: StepType, tool_name: str | None = None) -> None:
    icon = _STEP_ICONS.get(step_type, "•")
    label = step_type.value.upper()
    suffix = f" [{tool_name}]" if tool_name else ""
    print(f"\n{_SEP}")
    print(f"{icon}  {label}{suffix}")
    print(_SEP)


def _print_content(content: str, max_lines: int = 30) -> None:
    lines = content.splitlines()
    for line in lines[:max_lines]:
        print(textwrap.fill(line, width=72, subsequent_indent="   ") if len(line) > 72 else line)
    if len(lines) > max_lines:
        print(f"   ... ({len(lines) - max_lines} more lines)")


async def run_investigation(alert_key: str) -> int:
    """Run one investigation and print results. Returns 0 on success, 1 on error."""
    try:
        settings = Settings()
    except Exception as exc:
        print(f"ERROR: Failed to load settings -- {exc}")
        print("Make sure .env exists with required keys. See .env.example.")
        return 1

    alert = ALERTS.get(alert_key)
    if alert is None:
        print(f"ERROR: Unknown alert key {alert_key!r}. Choose from: {list(ALERTS)}")
        return 1

    print(f"\n{'='*72}")
    print(f"  AgentSRE Investigation")
    print(f"  Service : {alert['service']}")
    print(f"  Metric  : {alert['metric']}")
    print(f"  Value   : {alert['value']} (threshold: {alert['threshold']})")
    print(f"  Time    : {alert['timestamp']}")
    print(f"{'='*72}\n")

    # Simple step printer as a fake websocket
    class StepPrinter:
        async def send_json(self, payload: dict) -> None:
            step_type = StepType(payload["type"])
            _print_step_header(step_type, payload.get("tool_name"))
            _print_content(payload.get("content", ""))
            if payload.get("duration_ms"):
                print(f"\n   ⏱  {payload['duration_ms']:.0f}ms")

    result = await investigate(
        alert=alert,
        settings=settings,
        websocket=StepPrinter(),
    )

    print(f"\n{'='*72}")
    if result.status == InvestigationStatus.COMPLETE and result.diagnosis:
        d = result.diagnosis
        print(f"  INVESTIGATION COMPLETE ({result.iterations_used} iterations)")
        print(f"{'='*72}")
        print(f"\nROOT CAUSE : {d.root_cause}")
        print(f"CONFIDENCE : {d.confidence.upper()}")
        if d.evidence:
            print("\nEVIDENCE:")
            for ev in d.evidence:
                print(f"  - {ev}")
        if d.recommended_fix:
            print("\nRECOMMENDED FIX:")
            for i, step in enumerate(d.recommended_fix, 1):
                print(f"  {i}. {step}")
        if d.similar_incidents:
            print("\nSIMILAR PAST INCIDENTS:")
            for inc in d.similar_incidents:
                print(f"  - {inc}")
        else:
            print("\nSIMILAR PAST INCIDENTS: None found")
        return 0

    elif result.status == InvestigationStatus.ERROR:
        print(f"  INVESTIGATION FAILED")
        print(f"{'='*72}")
        print(f"  Error: {result.error}")
        return 1

    else:
        print(f"  INVESTIGATION ENDED — no diagnosis produced")
        print(f"  Status: {result.status.value}, Iterations: {result.iterations_used}")
        return 1


def main() -> None:
    alert_key = sys.argv[1] if len(sys.argv) > 1 else "latency"
    exit_code = asyncio.run(run_investigation(alert_key))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
