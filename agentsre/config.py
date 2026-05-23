"""
agentsre/config.py

Central configuration loaded from environment variables / .env file.
All other modules import settings from here rather than reading
env vars directly.
"""

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # Anthropic
    anthropic_api_key: str = Field(..., description="Anthropic API key for Claude")
    claude_model: str = Field(
        default="claude-sonnet-4-20250514",
        description="Claude model for the final diagnosis iteration",
    )
    claude_fast_model: str = Field(
        default="claude-haiku-4-5-20251001",
        description="Fast model for intermediate reasoning iterations",
    )

    # OpenAI (embeddings only)
    openai_api_key: str = Field(..., description="OpenAI API key for embeddings")
    embedding_model: str = Field(
        default="text-embedding-3-small",
        description="Embedding model for vector search",
    )

    # Datadog
    dd_api_key: str = Field(..., description="Datadog API key")
    dd_app_key: str = Field(..., description="Datadog Application key")
    dd_site: str = Field(default="datadoghq.com", description="Datadog site")
    dd_llmobs_ml_app: str = Field(default="agentsre", description="LLM Observability app name")

    # ClickHouse
    clickhouse_host: str = Field(default="localhost", description="ClickHouse host")
    clickhouse_port: int = Field(default=8123, description="ClickHouse HTTP port")
    clickhouse_user: str = Field(default="default", description="ClickHouse user")
    clickhouse_password: str = Field(default="", description="ClickHouse password")
    clickhouse_database: str = Field(default="agentsre", description="ClickHouse database name")
    clickhouse_secure: bool = Field(
        default=False, description="Use HTTPS for ClickHouse connection"
    )

    # Nimble
    nimble_api_key: str = Field(..., description="Nimble API key")
    nimble_base_url: str = Field(
        default="https://api.webit.live/api/v1/realtime/web",
        description="Nimble Web API base URL",
    )

    # Agent
    max_agent_iterations: int = Field(
        default=4, description="Max reasoning iterations per investigation"
    )

    # Server
    api_host: str = Field(default="0.0.0.0", description="API server host")
    api_port: int = Field(default=8000, description="API server port")
    log_level: str = Field(default="INFO", description="Logging level")

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": False,
    }
