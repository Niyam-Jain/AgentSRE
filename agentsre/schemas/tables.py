"""
agentsre/schemas/tables.py

ClickHouse table definitions for the AgentSRE incident history database.

Tables:
    incidents -- Historical incident records with vector embeddings for
                 similarity search. Stores service, severity, description,
                 root cause, resolution, and a 1536-dim embedding vector.

    runbooks  -- Step-by-step resolution instructions linked to past
                 incidents. Includes CLI commands for automated remediation.
"""

INCIDENTS_TABLE = """
CREATE TABLE IF NOT EXISTS {database}.incidents (
    id UUID DEFAULT generateUUIDv4(),
    created_at DateTime DEFAULT now(),
    service String,
    severity Enum8('P1' = 1, 'P2' = 2, 'P3' = 3),
    title String,
    description String,
    root_cause String,
    resolution String,
    duration_minutes UInt32,
    tags Array(String),
    embedding Array(Float32)
) ENGINE = MergeTree()
ORDER BY created_at
"""

RUNBOOKS_TABLE = """
CREATE TABLE IF NOT EXISTS {database}.runbooks (
    id UUID DEFAULT generateUUIDv4(),
    incident_id UUID,
    title String,
    steps Array(String),
    commands Array(String),
    verified Bool DEFAULT false
) ENGINE = MergeTree()
ORDER BY incident_id
"""

DROP_INCIDENTS = "DROP TABLE IF EXISTS {database}.incidents"
DROP_RUNBOOKS = "DROP TABLE IF EXISTS {database}.runbooks"


def create_tables(client, database: str = "agentsre") -> None:
    """Create the agentsre database and tables if they don't exist."""
    client.command(f"CREATE DATABASE IF NOT EXISTS {database}")
    client.command(INCIDENTS_TABLE.format(database=database))
    client.command(RUNBOOKS_TABLE.format(database=database))


def drop_tables(client, database: str = "agentsre") -> None:
    """Drop and recreate all tables (used by --reset flag in seed script)."""
    client.command(DROP_RUNBOOKS.format(database=database))
    client.command(DROP_INCIDENTS.format(database=database))
