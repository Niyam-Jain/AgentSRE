"""
scripts/test_e2e.py

End-to-end test: triggers a full investigation against live APIs and
validates the output structure and content quality.

Prerequisites:
  - .env file with all required API keys
  - ClickHouse running and seeded (`make seed`)
  - Datadog data injected (`make inject`)

Usage:
    python scripts/test_e2e.py
    python scripts/test_e2e.py --scenario cert_expiry
"""

import argparse
import asyncio
import sys
from datetime import timezone

from agentsre.agent.engine import InvestigationStatus, investigate
from agentsre.config import Settings

# ── Alert payloads per scenario ────────────────────────────────────────────────

ALERTS: dict[str, dict] = {
    "db_driver_regression": {
        "service": "payment-service",
        "metric": "trace.fastapi.request.duration.by.service.99p",
        "value": 5200,
        "threshold": 2000,
        "timestamp": "2026-05-17T14:32:00Z",
    },
    "cert_expiry": {
        "service": "auth-service",
        "metric": "trace.fastapi.request.errors.rate",
        "value": 0.45,
        "threshold": 0.05,
        "timestamp": "2026-05-17T14:32:00Z",
    },
    "rate_limit": {
        "service": "api-gateway",
        "metric": "http.status_code.429.count",
        "value": 342,
        "threshold": 10,
        "timestamp": "2026-05-17T14:32:00Z",
    },
    "memory_leak": {
        "service": "search-service",
        "metric": "system.mem.used.pct",
        "value": 94.5,
        "threshold": 80.0,
        "timestamp": "2026-05-17T14:32:00Z",
    },
}

# Keywords that should appear in root_cause for each scenario
EXPECTED_KEYWORDS: dict[str, list[str]] = {
    "db_driver_regression": ["connection", "pool", "driver", "database", "pg", "timeout"],
    "cert_expiry":          ["certificate", "tls", "ssl", "expir", "x509"],
    "rate_limit":           ["rate", "limit", "429", "throttle", "upstream"],
    "memory_leak":          ["memory", "leak", "heap", "cache", "oom"],
}

# ── Step icon helpers ──────────────────────────────────────────────────────────

STEP_ICONS = {
    "reasoning":   "🧠",
    "tool_call":   "🔧",
    "tool_result": "📊",
    "diagnosis":   "✅",
}


def _icon(step_type: str) -> str:
    return STEP_ICONS.get(step_type, "•")


# ── Validation ─────────────────────────────────────────────────────────────────


def _run_checks(result, scenario: str) -> list[tuple[str, bool]]:
    checks: list[tuple[str, bool]] = []

    checks.append(("Investigation completed", result.status == InvestigationStatus.COMPLETE))
    checks.append(("Has diagnosis", result.diagnosis is not None))

    tool_prefixes = {
        s.tool_name.split("_")[0]
        for s in result.steps
        if s.tool_name
    }
    checks.append(("Used 2+ tool types", len(tool_prefixes) >= 2))

    if result.diagnosis:
        rca = result.diagnosis.root_cause.lower()
        keywords = EXPECTED_KEYWORDS.get(scenario, [])
        has_keywords = any(kw in rca for kw in keywords)
        checks.append(("Diagnosis mentions relevant terms", has_keywords))
        checks.append(("Confidence not low", result.diagnosis.confidence != "low"))
        checks.append(("Has evidence items", len(result.diagnosis.evidence) > 0))
        checks.append(("Has recommended fix", len(result.diagnosis.recommended_fix) > 0))

    return checks


# ── Main ───────────────────────────────────────────────────────────────────────


async def run(scenario: str) -> bool:
    settings = Settings()
    alert = ALERTS[scenario]

    print("=" * 60)
    print(f"AgentSRE End-to-End Test  —  scenario: {scenario}")
    print("=" * 60)
    print()

    step_count = 0

    async def on_step(step) -> None:
        nonlocal step_count
        step_count += 1
        icon = _icon(step.type.value if hasattr(step.type, "value") else str(step.type))
        summary = (step.summary or "")[:120]
        tool = f"  [{step.tool_name}]" if step.tool_name else ""
        duration = f"  {step.duration_ms}ms" if step.duration_ms else ""
        print(f"  {icon} {step.type.value if hasattr(step.type, 'value') else step.type}{tool}{duration}")
        print(f"     {summary}")

    result = await investigate(alert, settings, on_step=on_step)

    # ── Summary ──
    print()
    print(f"Status:    {result.status.value}")
    print(f"Steps:     {len(result.steps)}")
    print(f"Duration:  {result.total_duration_ms}ms")
    print(f"Tokens:    {result.total_tokens}")
    print(f"Iterations:{result.iterations}")

    if result.diagnosis:
        print()
        print("── Diagnosis ──")
        print(f"Root cause:  {result.diagnosis.root_cause}")
        print(f"Confidence:  {result.diagnosis.confidence}")
        if result.diagnosis.evidence:
            print("Evidence:")
            for ev in result.diagnosis.evidence[:3]:
                print(f"  • {ev}")
        if result.diagnosis.recommended_fix:
            print("Fix:")
            for fix in result.diagnosis.recommended_fix[:3]:
                print(f"  → {fix}")
        if result.diagnosis.similar_incidents:
            print(f"Similar incidents: {', '.join(result.diagnosis.similar_incidents[:3])}")

    # ── Checks ──
    checks = _run_checks(result, scenario)
    print()
    print("── Validation ──")
    all_pass = True
    for name, passed in checks:
        icon = "✓" if passed else "✗"
        print(f"  {icon} {'PASS' if passed else 'FAIL'}: {name}")
        if not passed:
            all_pass = False

    passed_count = sum(1 for _, p in checks if p)
    print()
    print(f"{passed_count}/{len(checks)} checks passed")
    if all_pass:
        print("ALL CHECKS PASSED")
    else:
        print("SOME CHECKS FAILED")

    return all_pass


def main() -> None:
    parser = argparse.ArgumentParser(description="End-to-end AgentSRE investigation test")
    parser.add_argument(
        "--scenario",
        default="db_driver_regression",
        choices=list(ALERTS.keys()),
        help="Scenario to test (default: db_driver_regression)",
    )
    args = parser.parse_args()

    ok = asyncio.run(run(args.scenario))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
