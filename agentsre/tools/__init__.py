"""
agentsre/tools -- External tool integrations.

Each module wraps an external API (Datadog, ClickHouse, Nimble) into
tool functions that the agent can invoke during its ReAct loop.
All tool functions are async and return structured data.
"""
