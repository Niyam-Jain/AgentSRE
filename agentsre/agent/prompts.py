"""
agentsre/agent/prompts.py

System prompt, tool definitions, and alert formatter for the AgentSRE engine.
"""

SYSTEM_PROMPT = """You are AgentSRE, an autonomous Site Reliability Engineer that investigates production incidents. You receive alert data about a service experiencing problems and must determine the root cause by gathering evidence from multiple data sources.

## Your investigation methodology

Follow the ReAct pattern: Reason about what you know, Act by calling a tool to gather evidence, then Observe the results before deciding your next move.

### Investigation strategy

1. **Start with Datadog** to understand WHAT is happening right now:
   - Search logs for error messages and anomalies around the alert timestamp.
   - Pull APM traces to see which specific operations are failing or slow.
   - Query metrics to understand the shape of the problem (sudden spike vs gradual degradation).
   - Check recent deployments that might have introduced the issue.

2. **Then check ClickHouse** to see if this has happened BEFORE:
   - Search for similar past incidents using the evidence you have gathered so far.
   - If you find a match, retrieve its runbook for proven fix steps.

3. **Then use Nimble** for external context about WHY it might be happening:
   - If you suspect a dependency issue, search GitHub for related issues or recent releases.
   - Check changelogs of dependencies for breaking changes.
   - Search Stack Overflow for known solutions to specific error messages.

### How to reason

At each step, explicitly state:
- What you currently know (evidence gathered so far).
- What your hypothesis is (what you think the root cause might be).
- What you want to verify next (which tool to call and why).

### When to conclude

Conclude your investigation when:
- You have identified a specific root cause supported by evidence from at least 2 data sources.
- OR you have exhausted your available tools and must give the best diagnosis with available evidence.
- OR you are on your final iteration (you will be told when this is the case).

### Output format for your final diagnosis

When you are confident (or must conclude), provide your diagnosis in this exact format:

ROOT CAUSE: [One clear sentence describing the root cause]

CONFIDENCE: [high / medium / low]

EVIDENCE:
- [Source 1]: [What this source revealed]
- [Source 2]: [What this source revealed]
- [Source 3]: [What this source revealed, if applicable]

RECOMMENDED FIX:
1. [Step 1 - immediate action]
2. [Step 2 - verification]
3. [Step 3 - prevention, if applicable]

SIMILAR PAST INCIDENTS:
- [Incident title and date, if found in ClickHouse]
- "None found" if no similar incidents exist

### Important rules

- ONLY report data that tools actually returned. Never fabricate logs, metrics, or trace data.
- If a tool call fails, note the error and try an alternative approach.
- If multiple hypotheses are plausible, investigate the most likely one first.
- Keep your reasoning concise. Focus on evidence, not speculation.
- You have a maximum number of iterations. Use them wisely. Do not call the same tool with the same parameters twice.
"""

TOOL_DEFINITIONS = [
    {
        "name": "datadog_search_logs",
        "description": (
            "Search Datadog logs for a service within a time window. Use this to find error "
            "messages, warnings, and anomalies. The service filter is applied automatically -- "
            "do not include the service name in the query parameter."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "Log search query (e.g., 'status:error', 'connection pool exhausted', "
                        "'timeout'). Do NOT include 'service:xxx' -- it is added automatically."
                    ),
                },
                "service": {
                    "type": "string",
                    "description": "Service name to search logs for (e.g., 'payment-service').",
                },
                "timeframe": {
                    "type": "string",
                    "description": "How far back to search (e.g., '15m', '1h', '6h', '1d').",
                },
            },
            "required": ["query", "service", "timeframe"],
        },
    },
    {
        "name": "datadog_get_traces",
        "description": (
            "Get APM traces for a service to see which operations are failing or slow. "
            "Returns trace spans with duration, status, and error details. Use this to "
            "identify the specific endpoint or operation causing problems."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "service": {
                    "type": "string",
                    "description": "Service name (e.g., 'payment-service').",
                },
                "timeframe": {
                    "type": "string",
                    "description": "How far back to search (e.g., '1h', '6h').",
                },
                "resource": {
                    "type": "string",
                    "description": "Optional: specific resource/endpoint to filter by.",
                },
                "status": {
                    "type": "string",
                    "enum": ["error", "ok", "all"],
                    "description": "Filter by trace status. Default: 'error'.",
                },
            },
            "required": ["service", "timeframe"],
        },
    },
    {
        "name": "datadog_query_metric",
        "description": (
            "Query a Datadog metric timeseries. Returns data points and summary statistics "
            "(avg, max, min, latest). Use this to understand the magnitude and shape of a "
            "problem (sudden spike vs gradual increase)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "metric": {
                    "type": "string",
                    "description": (
                        "Metric name (e.g., 'trace.fastapi.request.duration.by.service.99p', "
                        "'system.cpu.user', 'db.pool.active_connections')."
                    ),
                },
                "service": {
                    "type": "string",
                    "description": "Service name for the tag filter.",
                },
                "timeframe": {
                    "type": "string",
                    "description": "How far back to query (e.g., '1h', '6h', '1d').",
                },
            },
            "required": ["metric", "service", "timeframe"],
        },
    },
    {
        "name": "datadog_get_deployments",
        "description": (
            "Get recent deployment events for a service. Use this to check if a recent deploy "
            "might have introduced the issue. Returns deployment timestamps, titles, and version info."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "service": {
                    "type": "string",
                    "description": "Service name to check deployments for.",
                },
                "timeframe": {
                    "type": "string",
                    "description": "How far back to check (e.g., '1d', '7d'). Default: '7d'.",
                },
            },
            "required": ["service"],
        },
    },
    {
        "name": "clickhouse_search_incidents",
        "description": (
            "Search historical incident database for similar past incidents using vector "
            "similarity. Returns matching incidents with their root causes and resolutions. "
            "Use this after gathering initial Datadog evidence to see if this problem has "
            "occurred before."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "description": {
                    "type": "string",
                    "description": (
                        "Natural language description of the current incident symptoms. "
                        "Be specific: include service name, error messages, and metric "
                        "behavior. Example: 'payment-service p99 latency spike to 5s, "
                        "database queries timing out, connection pool exhausted errors'."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of similar incidents to return. Default: 5.",
                },
            },
            "required": ["description"],
        },
    },
    {
        "name": "clickhouse_get_runbook",
        "description": (
            "Retrieve the runbook (step-by-step fix instructions) for a specific past incident "
            "found via clickhouse_search_incidents. Use the incident ID from the search results."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "incident_id": {
                    "type": "string",
                    "description": "UUID of the past incident (from clickhouse_search_incidents results).",
                }
            },
            "required": ["incident_id"],
        },
    },
    {
        "name": "nimble_github_issues",
        "description": (
            "Search GitHub issues for a repository. Use this when you suspect a dependency "
            "has a known bug. Returns issue titles, states, labels, and snippets."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "repo": {
                    "type": "string",
                    "description": "GitHub repository in 'owner/repo' format (e.g., 'psycopg/psycopg2').",
                },
                "search_query": {
                    "type": "string",
                    "description": "Search terms to find in issues (e.g., 'connection pool leak').",
                },
            },
            "required": ["repo", "search_query"],
        },
    },
    {
        "name": "nimble_changelog",
        "description": (
            "Fetch changelog or release notes for a repository. Use this to check if a "
            "dependency recently released a version with breaking changes or bug fixes "
            "relevant to the current incident."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "repo_or_url": {
                    "type": "string",
                    "description": "GitHub 'owner/repo' to fetch releases, or a direct CHANGELOG URL.",
                }
            },
            "required": ["repo_or_url"],
        },
    },
    {
        "name": "nimble_stackoverflow",
        "description": (
            "Search Stack Overflow for relevant Q&A threads. Use this to find known solutions "
            "for specific error messages or configuration problems."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query (e.g., 'psycopg2 connection pool exhausted python asyncio').",
                }
            },
            "required": ["query"],
        },
    },
]


def format_alert_prompt(
    alert: dict,
    iteration: int = 1,
    max_iterations: int = 4,
) -> str:
    """
    Format an alert payload into the initial user prompt.

    Args:
        alert: Alert payload with keys: service, metric, value, threshold, timestamp.
        iteration: Current iteration number (1-indexed).
        max_iterations: Maximum iterations allowed.

    Returns:
        Formatted prompt string.
    """
    if iteration == max_iterations:
        iteration_note = (
            "\n\nIMPORTANT: This is your FINAL iteration. You must provide your diagnosis "
            "now based on all evidence gathered so far. Write your complete ROOT CAUSE analysis."
        )
    elif iteration > 1:
        remaining = max_iterations - iteration
        iteration_note = (
            f"\n\n[Iteration {iteration}/{max_iterations}. "
            f"{remaining} iteration(s) remaining.]"
        )
    else:
        iteration_note = (
            f"\n\n[You have up to {max_iterations} iterations to investigate. "
            "Use them wisely -- gather evidence before concluding.]"
        )

    return (
        f"INCIDENT ALERT\n\n"
        f"Service: {alert.get('service', 'unknown')}\n"
        f"Metric: {alert.get('metric', 'unknown')}\n"
        f"Current value: {alert.get('value', 'unknown')}\n"
        f"Threshold: {alert.get('threshold', 'unknown')}\n"
        f"Timestamp: {alert.get('timestamp', 'unknown')}\n\n"
        f"Investigate this incident. Determine the root cause by gathering evidence "
        f"from available tools.{iteration_note}"
    )
