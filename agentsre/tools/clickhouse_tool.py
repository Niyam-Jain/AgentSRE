"""
agentsre/tools/clickhouse_tool.py

ClickHouse query wrapper providing tool functions for the agent:

  search_similar_incidents -- Vector similarity search against historical
      incidents using cosineDistance on embeddings.

  get_runbook -- Fetches step-by-step resolution instructions for a
      specific past incident.

  get_clickhouse_client -- Factory that creates a clickhouse_connect Client
      from application settings.

All functions accept explicit parameters (no global state) so they can
be tested in isolation and traced by Datadog LLM Observability.
"""

from __future__ import annotations

import logging
from typing import Any

import clickhouse_connect
from clickhouse_connect.driver.exceptions import Error as ClickHouseError

from agentsre.tools.embeddings import generate_embedding

logger = logging.getLogger(__name__)


def get_clickhouse_client(
    host: str = "localhost",
    port: int = 8123,
    username: str = "default",
    password: str = "",
    database: str = "agentsre",
    secure: bool = False,
) -> clickhouse_connect.driver.Client:
    """
    Create a ClickHouse client from connection parameters.

    Raises:
        ClickHouseError: If the connection cannot be established.
    """
    try:
        client = clickhouse_connect.get_client(
            host=host,
            port=port,
            username=username,
            password=password,
            database=database,
            secure=secure,
        )
        # Test the connection
        client.command("SELECT 1")
        return client
    except ClickHouseError as exc:
        logger.error("Failed to connect to ClickHouse at %s:%d -- %s", host, port, exc)
        raise


async def search_similar_incidents(
    description: str,
    client: Any,
    api_key: str,
    database: str = "agentsre",
    limit: int = 5,
    model: str = "text-embedding-3-small",
) -> list[dict]:
    """
    Find past incidents similar to the given description using vector similarity.

    1. Generates an embedding for the input description.
    2. Queries ClickHouse using cosineDistance() to find closest matches.
    3. Returns the top N incidents with similarity scores.

    Args:
        description: Natural language description of the current incident.
        client: clickhouse_connect Client instance.
        api_key: OpenAI API key for embedding generation.
        database: ClickHouse database name.
        limit: Maximum number of results to return.
        model: Embedding model name.

    Returns:
        List of dicts with keys: id, service, severity, title, description,
        root_cause, resolution, duration_minutes, tags, similarity_score.
        Sorted by similarity (lower score = more similar).
    """
    try:
        # Generate embedding for the search query
        query_embedding = await generate_embedding(description, api_key=api_key, model=model)

        # Query ClickHouse with cosineDistance
        query = f"""
            SELECT
                id,
                service,
                severity,
                title,
                description,
                root_cause,
                resolution,
                duration_minutes,
                tags,
                cosineDistance(embedding, {{query_embedding:Array(Float32)}}) AS similarity_score
            FROM {database}.incidents
            WHERE length(embedding) > 0
            ORDER BY similarity_score ASC
            LIMIT {{limit:UInt8}}
        """

        result = client.query(
            query,
            parameters={
                "query_embedding": query_embedding,
                "limit": limit,
            },
        )

        incidents = []
        for row in result.result_rows:
            incidents.append(
                {
                    "id": str(row[0]),
                    "service": row[1],
                    "severity": row[2],
                    "title": row[3],
                    "description": row[4],
                    "root_cause": row[5],
                    "resolution": row[6],
                    "duration_minutes": row[7],
                    "tags": row[8],
                    "similarity_score": round(row[9], 4),
                }
            )

        return incidents

    except ClickHouseError as exc:
        logger.error("ClickHouse query failed: %s", exc)
        return [
            {
                "error": f"ClickHouse query failed: {exc}",
                "message": "Unable to search historical incidents. ClickHouse may be unavailable.",
            }
        ]
    except Exception as exc:
        logger.error("Unexpected error in search_similar_incidents: %s", exc)
        return [
            {
                "error": f"Embedding or query error: {exc}",
                "message": "Failed to generate embedding or query incidents.",
            }
        ]


async def get_runbook(
    incident_id: str,
    client: Any,
    database: str = "agentsre",
) -> dict | None:
    """
    Fetch the runbook associated with a past incident.

    Args:
        incident_id: UUID string of the incident.
        client: clickhouse_connect Client instance.
        database: ClickHouse database name.

    Returns:
        Dict with keys: id, title, steps, commands, verified.
        None if no runbook exists for this incident.
    """
    try:
        query = f"""
            SELECT id, title, steps, commands, verified
            FROM {database}.runbooks
            WHERE incident_id = {{incident_id:UUID}}
            LIMIT 1
        """

        result = client.query(query, parameters={"incident_id": incident_id})

        if not result.result_rows:
            return None

        row = result.result_rows[0]
        return {
            "id": str(row[0]),
            "title": row[1],
            "steps": row[2],
            "commands": row[3],
            "verified": row[4],
        }

    except ClickHouseError as exc:
        logger.error("ClickHouse runbook query failed: %s", exc)
        return {
            "error": f"ClickHouse query failed: {exc}",
            "message": "Unable to fetch runbook. ClickHouse may be unavailable.",
        }
    except Exception as exc:
        logger.error("Unexpected error in get_runbook: %s", exc)
        return {
            "error": f"Query error: {exc}",
            "message": "Failed to fetch runbook for this incident.",
        }
