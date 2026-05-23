"""
agentsre/api/main.py

FastAPI application factory with lifespan events, dependency injection,
CORS middleware, and route registration.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from agentsre.api.dependencies import get_settings
from agentsre.api.routes import router

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Startup: initialise Datadog LLM Observability. Shutdown: log goodbye."""
    try:
        settings = get_settings()
        from agentsre.tools.datadog_tool import init_llm_observability

        init_llm_observability(
            dd_api_key=settings.dd_api_key,
            dd_site=settings.dd_site,
            ml_app=settings.dd_llmobs_ml_app,
        )
        logger.info("Datadog LLM Observability initialised")
    except Exception as exc:
        logger.warning("LLM Observability init failed (non-fatal): %s", exc)

    logger.info("AgentSRE API server started")
    yield
    logger.info("AgentSRE API server shutting down")


def create_app() -> FastAPI:
    app = FastAPI(
        title="AgentSRE",
        description="Autonomous incident investigation agent",
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://localhost:3000",
            "http://127.0.0.1:5173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(router)

    @app.get("/health")
    async def health():
        return {"status": "ok", "service": "agentsre"}

    return app


app = create_app()
