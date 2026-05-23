"""
scripts/test_tools.py

Quick smoke test for each tool module. Calls each tool function with
sample inputs and verifies that the external APIs respond correctly.

Requires valid API keys in .env. Not a unit test -- this hits real APIs.
Results are printed in a human-readable format so you can eyeball them.

Usage:
    python scripts/test_tools.py
    # or
    make test-tools
"""

import asyncio
import sys

from dotenv import load_dotenv

sys.path.insert(0, ".")

load_dotenv()

from agentsre.config import Settings
from agentsre.tools.datadog_tool import (
    get_recent_deployments,
    get_traces,
    query_metric,
    search_logs,
)
from agentsre.tools.nimble_tool import (
    scrape_changelog,
    scrape_github_issues,
    search_stackoverflow,
)


def _status(result: dict) -> str:
    if result.get("success"):
        data = result.get("data", [])
        if isinstance(data, list):
            return f"OK ({len(data)} items)"
        if isinstance(data, dict):
            return f"OK (point_count={data.get('point_count', '?')})"
        return "OK"
    return f"FAIL: {result.get('error', 'unknown error')}"


async def test_datadog_tools(settings: Settings) -> int:
    """Smoke test all Datadog tool functions. Returns count of failures."""
    creds = {
        "dd_api_key": settings.dd_api_key,
        "dd_app_key": settings.dd_app_key,
        "dd_site": settings.dd_site,
    }
    failures = 0

    print("\n=== Datadog Tool Smoke Tests ===\n")

    # 1. search_logs -- broad wildcard to confirm auth works even if no data
    print("1. search_logs('*', 'payment-service', '1h') ...")
    result = await search_logs(query="*", service="payment-service", timeframe="1h", **creds)
    status = _status(result)
    print(f"   {status}")
    if not result["success"]:
        failures += 1

    # 2. search_logs with specific error query
    print("2. search_logs('status:error', 'payment-service', '6h') ...")
    result = await search_logs(
        query="status:error", service="payment-service", timeframe="6h", **creds
    )
    status = _status(result)
    print(f"   {status}")
    if not result["success"]:
        failures += 1

    # 3. get_traces -- error traces
    print("3. get_traces('payment-service', '1h', status='error') ...")
    result = await get_traces(
        service="payment-service", timeframe="1h", status="error", **creds
    )
    status = _status(result)
    print(f"   {status}")
    if not result["success"]:
        failures += 1

    # 4. get_traces -- all statuses
    print("4. get_traces('api-gateway', '6h', status='all') ...")
    result = await get_traces(
        service="api-gateway", timeframe="6h", status="all", **creds
    )
    status = _status(result)
    print(f"   {status}")
    if not result["success"]:
        failures += 1

    # 5. query_metric
    print("5. query_metric('trace.fastapi.request.duration.by.service.99p', 'payment-service', '1h') ...")
    result = await query_metric(
        metric="trace.fastapi.request.duration.by.service.99p",
        service="payment-service",
        timeframe="1h",
        **creds,
    )
    status = _status(result)
    print(f"   {status}")
    if result["success"] and result["data"]["point_count"] > 0:
        d = result["data"]
        print(f"   avg={d['avg']}  max={d['max']}  min={d['min']}  latest={d['latest']}")
    if not result["success"]:
        failures += 1

    # 6. get_recent_deployments
    print("6. get_recent_deployments('payment-service', '7d') ...")
    result = await get_recent_deployments(
        service="payment-service", timeframe="7d", **creds
    )
    status = _status(result)
    print(f"   {status}")
    if result["success"] and result["data"]:
        print(f"   Latest: {result['data'][0]['title']}")
    if not result["success"]:
        failures += 1

    return failures


async def test_nimble_tools(settings: Settings) -> int:
    """Smoke test all Nimble tool functions. Returns count of failures."""
    nimble_creds = {
        "nimble_api_key": settings.nimble_api_key,
        "nimble_base_url": settings.nimble_base_url,
    }
    failures = 0

    print("\n=== Nimble Tool Smoke Tests ===\n")

    # 1. scrape_github_issues -- real public repo
    print("1. scrape_github_issues('psycopg/psycopg2', 'connection pool') ...")
    result = await scrape_github_issues(
        repo="psycopg/psycopg2",
        search_query="connection pool",
        **nimble_creds,
    )
    status = _status(result)
    print(f"   {status}")
    if result["success"] and result["data"]:
        for issue in result["data"][:2]:
            print(f"   - #{issue['number']}: {issue['title']}")
    if not result["success"]:
        failures += 1

    # 2. scrape_changelog
    print("2. scrape_changelog('psycopg/psycopg2') ...")
    result = await scrape_changelog(
        repo_or_url="psycopg/psycopg2",
        **nimble_creds,
    )
    status = _status(result)
    print(f"   {status}")
    if result["success"] and result["data"]:
        for entry in result["data"][:2]:
            print(f"   - {entry['version']}: {entry['title']}")
    if not result["success"]:
        failures += 1

    # 3. search_stackoverflow
    print("3. search_stackoverflow('psycopg2 connection pool exhausted python') ...")
    result = await search_stackoverflow(
        query="psycopg2 connection pool exhausted python",
        **nimble_creds,
    )
    status = _status(result)
    print(f"   {status}")
    if result["success"] and result["data"]:
        for q in result["data"][:2]:
            print(f"   - [{q['score']} votes] {q['title']}")
    if not result["success"]:
        failures += 1

    return failures


def main():
    try:
        settings = Settings()
    except Exception as exc:
        print(f"ERROR: Failed to load settings -- {exc}")
        print("Make sure .env exists with required keys. See .env.example.")
        sys.exit(1)

    async def _run_all():
        dd = await test_datadog_tools(settings)
        nb = await test_nimble_tools(settings)
        return dd + nb

    total_failures = asyncio.run(_run_all())

    print(f"\n{'='*50}")
    if total_failures == 0:
        print("All smoke tests passed.")
    else:
        print(f"{total_failures} test(s) failed.")
        sys.exit(1)


if __name__ == "__main__":
    main()
