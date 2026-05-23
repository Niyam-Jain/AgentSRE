"""
scripts/seed_clickhouse.py

Seeds ClickHouse with realistic incident history data for AgentSRE demos.
Generates embeddings for each incident description using OpenAI's API.

Usage:
    python scripts/seed_clickhouse.py                  # real embeddings
    python scripts/seed_clickhouse.py --skip-embeddings # random vectors
    python scripts/seed_clickhouse.py --reset           # drop + recreate tables first
"""

import argparse
import random
import sys
import uuid

import clickhouse_connect
from dotenv import load_dotenv

# Add project root to path so we can import agentsre modules
sys.path.insert(0, ".")

from agentsre.config import Settings
from agentsre.schemas.tables import create_tables, drop_tables
from agentsre.tools.embeddings import generate_embedding_sync
from scripts.incident_data import INCIDENTS, get_runbook_for_incident


EMBEDDING_DIM = 1536


def random_embedding() -> list[float]:
    """Generate a random 1536-dim vector for testing without OpenAI API."""
    return [random.gauss(0, 0.1) for _ in range(EMBEDDING_DIM)]


def main():
    parser = argparse.ArgumentParser(description="Seed ClickHouse with incident data")
    parser.add_argument(
        "--skip-embeddings",
        action="store_true",
        help="Use random vectors instead of real OpenAI embeddings",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Drop and recreate tables before seeding",
    )
    args = parser.parse_args()

    # Load environment
    load_dotenv()

    try:
        settings = Settings()
    except Exception as exc:
        print(f"ERROR: Failed to load settings from .env: {exc}")
        print("Make sure .env exists with required API keys. See .env.example.")
        sys.exit(1)

    # Connect to ClickHouse
    print(f"Connecting to ClickHouse at {settings.clickhouse_host}:{settings.clickhouse_port}...")
    try:
        client = clickhouse_connect.get_client(
            host=settings.clickhouse_host,
            port=settings.clickhouse_port,
            username=settings.clickhouse_user,
            password=settings.clickhouse_password,
            secure=settings.clickhouse_secure,
        )
        client.command("SELECT 1")
        print("Connected successfully.")
    except Exception as exc:
        print(f"ERROR: Failed to connect to ClickHouse: {exc}")
        print("Make sure ClickHouse is running: make db-up")
        sys.exit(1)

    db = settings.clickhouse_database

    # Reset if requested
    if args.reset:
        print("Dropping existing tables...")
        drop_tables(client, db)

    # Create tables
    print("Creating database and tables...")
    create_tables(client, db)

    # Check if data already exists
    count = client.command(f"SELECT count() FROM {db}.incidents")
    if count > 0:
        print(f"WARNING: {db}.incidents already has {count} rows.")
        print("Use --reset to drop and recreate, or proceeding will add duplicates.")
        resp = input("Continue? [y/N] ").strip().lower()
        if resp != "y":
            print("Aborted.")
            sys.exit(0)

    # Generate embeddings
    incident_rows = []
    runbook_rows = []
    total = len(INCIDENTS)

    for i, inc in enumerate(INCIDENTS, 1):
        print(f"  Generating embedding {i}/{total}: {inc['service']} -- {inc['title']}...")

        if args.skip_embeddings:
            embedding = random_embedding()
        else:
            try:
                embedding = generate_embedding_sync(
                    inc["description"],
                    api_key=settings.openai_api_key,
                    model=settings.embedding_model,
                )
            except Exception as exc:
                print(f"    WARNING: Embedding failed ({exc}), using random vector")
                embedding = random_embedding()

        inc_id = uuid.uuid4()

        incident_rows.append([
            inc_id,
            inc["created_at"],
            inc["service"],
            inc["severity"],
            inc["title"],
            inc["description"],
            inc["root_cause"],
            inc["resolution"],
            inc["duration_minutes"],
            inc["tags"],
            embedding,
        ])

        # Build runbook
        rb = get_runbook_for_incident(inc)
        runbook_rows.append([
            uuid.uuid4(),
            inc_id,
            rb["title"],
            rb["steps"],
            rb["commands"],
            True,
        ])

    # Insert incidents
    print(f"\nInserting {len(incident_rows)} incidents into {db}.incidents...")
    client.insert(
        f"{db}.incidents",
        incident_rows,
        column_names=[
            "id", "created_at", "service", "severity", "title",
            "description", "root_cause", "resolution", "duration_minutes",
            "tags", "embedding",
        ],
    )

    # Insert runbooks
    print(f"Inserting {len(runbook_rows)} runbooks into {db}.runbooks...")
    client.insert(
        f"{db}.runbooks",
        runbook_rows,
        column_names=["id", "incident_id", "title", "steps", "commands", "verified"],
    )

    # Verify
    inc_count = client.command(f"SELECT count() FROM {db}.incidents")
    rb_count = client.command(f"SELECT count() FROM {db}.runbooks")
    print(f"\n{'='*60}")
    print(f"Seeded {inc_count} incidents and {rb_count} runbooks.")

    # Test vector search
    if not args.skip_embeddings:
        print("\nRunning test vector search for 'connection pool exhausted payment service'...")
        try:
            test_emb = generate_embedding_sync(
                "connection pool exhausted payment service database latency",
                api_key=settings.openai_api_key,
                model=settings.embedding_model,
            )
            result = client.query(
                f"""
                SELECT service, title,
                       cosineDistance(embedding, {{q:Array(Float32)}}) AS score
                FROM {db}.incidents
                ORDER BY score ASC
                LIMIT 5
                """,
                parameters={"q": test_emb},
            )
            print("Top 5 similar incidents:")
            for row in result.result_rows:
                print(f"  [{row[2]:.4f}] {row[0]}: {row[1]}")
        except Exception as exc:
            print(f"  Test search failed: {exc}")
    else:
        print("\n(Skipped vector search test -- using random embeddings)")

    print(f"{'='*60}")
    print("Done!")


if __name__ == "__main__":
    main()
