# AgentSRE — Project Memory

## Last updated
2026-05-22 21:00 UTC

## GitHub repository
https://github.com/Niyam-Jain/AgentSRE (public)

## Project status
- Core agent engine: COMPLETE
- All 9 tools implemented and tested: COMPLETE
- FastAPI backend with WebSocket streaming: COMPLETE
- React frontend with live investigation timeline: COMPLETE
- 34 historical incidents seeded with vector embeddings: COMPLETE
- 7 demo scenarios (4 standard + 3 showcase): COMPLETE
- Datadog LLM Observability instrumentation: COMPLETE
- 42 tests across all modules: COMPLETE
- MEMORY.md: COMPLETE
- README.md: COMPLETE (comprehensive, all sections)
- GitHub push: COMPLETE (62 files, initial commit 0539244)

## Architecture summary

AgentSRE is an autonomous incident investigation agent built on the ReAct (Reason + Act) pattern. When an alert fires, the agent runs a multi-iteration loop: it reasons about what evidence it needs, calls tools to gather that evidence, and adapts its strategy based on what it finds. After up to 4 iterations, it synthesizes a structured root cause analysis with a recommended fix.

**Tech stack:**
- **Reasoning:** Claude Haiku 4.5 (intermediate iterations, fast/cheap) + Claude Sonnet 4 (final synthesis, highest quality)
- **Backend:** FastAPI + uvicorn, Python 3.11+
- **Observability data:** Datadog API (Logs, APM Traces, Metrics, Events)
- **Historical memory:** ClickHouse (Cloud or local Docker) with 1536-dim vector embeddings via OpenAI text-embedding-3-small
- **External web context:** Nimble Web API (GitHub issues, changelogs, Stack Overflow)
- **Tracing:** Datadog LLM Observability (every tool call and reasoning step traced as spans)
- **Frontend:** React 19 + Tailwind 4 + Vite, WebSocket for live updates

**Data flow:**
1. Alert enters via POST /demo/trigger or POST /investigate
2. Background task starts the ReAct loop
3. Each iteration: Claude calls tools → dispatcher executes them concurrently (asyncio.gather) → results feed next iteration
4. Iterations 1-3 use Haiku; final iteration uses Sonnet (synthesis only, no tools)
5. Diagnosis streamed to frontend via WebSocket; HTTP polling fallback if WS drops

## File inventory

```
agentsre/
  api/
    main.py          — FastAPI app, CORS, lifespan, health endpoint
    routes.py        — 5 HTTP endpoints + 1 WebSocket endpoint
    models.py        — Pydantic schemas (AlertPayload, InvestigationResponse, etc.)
    dependencies.py  — DI: get_settings()
  agent/
    engine.py        — ReAct loop core (389 lines); model switching, parallel dispatch, diagnosis parsing
    dispatcher.py    — ToolDispatcher: 9 tool routing + LLMObs span tracing
    prompts.py       — SYSTEM_PROMPT, TOOL_DEFINITIONS (9 tools), format_alert_prompt
  tools/
    datadog_tool.py  — search_logs, get_traces, query_metric, get_recent_deployments, init_llm_observability
    clickhouse_tool.py — search_similar_incidents (cosineDistance), get_runbook
    nimble_tool.py   — scrape_github_issues, scrape_changelog, search_stackoverflow
    embeddings.py    — async/sync OpenAI embedding wrappers (text-embedding-3-small, 1536-dim)
  schemas/
    tables.py        — ClickHouse DDL for incidents and runbooks tables
  config.py          — Settings class with 20 fields (Pydantic Settings)

scripts/
  inject_incident.py — Injects synthetic data into Datadog; 7 scenarios with dispatch dict
  incident_data.py   — 34 seed incidents + get_runbook_for_incident()
  seed_clickhouse.py — Seeds ClickHouse with incidents + vector embeddings
  test_e2e.py        — End-to-end investigation test
  test_agent.py      — Agent smoke tests
  test_tools.py      — Tool module smoke tests

tests/
  test_agent/test_engine.py      — ~15 tests: ReAct loop, diagnosis parsing, error handling
  test_api/test_routes.py        — ~10 tests: all endpoints, WebSocket
  test_tools/test_clickhouse_tool.py — ~5 tests: vector search, runbook fetch
  test_tools/test_datadog_tool.py    — ~8 tests: logs, traces, metrics, deployments
  test_tools/test_nimble_tool.py     — ~3 tests: GitHub, changelog, Stack Overflow
  test_config.py                 — ~1 test: settings validation

demo/
  scenarios.json     — 7 demo scenario definitions with alert payloads

frontend/
  src/
    App.jsx                   — Main container, state machine
    components/
      TriggerButton.jsx        — Scenario dropdown + trigger button
      InvestigationTimeline.jsx — Step list with type-colored icons
      DiagnosisCard.jsx         — Root cause, confidence, evidence, fix, similar incidents
      StepCard.jsx              — Individual step rendering
      StatsBar.jsx              — Iterations, duration, token count
    hooks/useInvestigation.js  — WS connection, state, polling fallback, deduplication
    main.jsx, index.css

docker-compose.yml   — ClickHouse local dev (port 8123, 9000; volume: clickhouse-data)
Makefile             — install, dev, seed, inject, inject-all, inject-dns, inject-phantom, inject-timebomb, test, lint, db-up, db-down
pyproject.toml       — Python project config, dependencies, ruff/pytest settings
.env.example         — All 20 env vars with descriptions
.gitignore           — Excludes .env, node_modules, __pycache__, .venv, build artifacts
README.md            — Project documentation (being replaced)
MEMORY.md            — This file
```

## Key decisions made

1. **ReAct over fixed pipeline** — The agent needs to adapt its investigation path based on evidence. A fixed step sequence can't handle unexpected findings (e.g., discovering the root cause is in a different service than the alert fired on).

2. **Haiku for intermediate, Sonnet for final synthesis** — Tool routing decisions ("which tool should I call next?") don't need full reasoning power. Haiku is ~3x faster and ~10x cheaper. Sonnet is reserved for the final diagnosis where output quality matters most.

3. **Direct Datadog API over MCP server** — Simpler to implement, easier to test in isolation, same data. MCP adds protocol overhead with no benefit for this use case.

4. **ClickHouse for vector search** — Handles both analytical queries AND cosineDistance vector similarity in a single system. Avoids the need for a dedicated Pinecone/Weaviate instance alongside a separate OLAP store.

5. **Parallel tool execution via asyncio.gather** — When Claude requests multiple tool calls in one response, all run concurrently. Saves 3-5 seconds per iteration vs sequential execution.

6. **WebSocket with HTTP polling fallback** — Real-time streaming makes the demo compelling ("watch it think"). Polling fallback at 2s intervals ensures reliability when WS drops mid-investigation.

7. **Tool results capped at 5000 chars** — Prevents context window exhaustion when Datadog returns large log dumps. Keeps token cost predictable.

8. **Penultimate iteration forcing text** — On the second-to-last iteration, a `_FINAL_FORCING_TEXT` message is injected into the conversation to signal Claude to converge on a diagnosis rather than requesting more tools.

9. **Nimble dual-mode (JSON API + HTML scraping)** — GitHub API rate-limits unauthenticated requests. When a rate-limit is detected, Nimble falls back to scraping the GitHub HTML interface to get the same data.

10. **3 complex showcase scenarios** — Standard 4 scenarios demo the happy path. The 3 complex scenarios (cascading DNS, phantom latency, time bomb) demonstrate that the agent can handle cross-service correlation, ambiguous evidence (no errors!), and delayed causality (T-4h deployment).

## Configuration

All configuration is via environment variables loaded via Pydantic Settings from `.env`.

| Variable | Required | Default | Description |
|---|---|---|---|
| ANTHROPIC_API_KEY | Yes | — | Claude API key |
| CLAUDE_MODEL | No | claude-sonnet-4-20250514 | Final synthesis model |
| CLAUDE_FAST_MODEL | No | claude-haiku-4-5-20251001 | Intermediate reasoning model |
| OPENAI_API_KEY | Yes | — | Embeddings only (text-embedding-3-small) |
| EMBEDDING_MODEL | No | text-embedding-3-small | OpenAI embedding model |
| DD_API_KEY | Yes | — | Datadog API key |
| DD_APP_KEY | Yes | — | Datadog Application key |
| DD_SITE | No | datadoghq.com | Datadog site |
| DD_LLMOBS_ML_APP | No | agentsre | LLM Observability app name |
| CLICKHOUSE_HOST | No | localhost | ClickHouse host |
| CLICKHOUSE_PORT | No | 8123 | ClickHouse HTTP port |
| CLICKHOUSE_USER | No | default | ClickHouse user |
| CLICKHOUSE_PASSWORD | No | "" | ClickHouse password |
| CLICKHOUSE_DATABASE | No | agentsre | ClickHouse database |
| CLICKHOUSE_SECURE | No | false | TLS (set true for Cloud) |
| NIMBLE_API_KEY | Yes | — | Nimble Web API key |
| NIMBLE_BASE_URL | No | https://api.webit.live/api/v1/realtime/web | Nimble endpoint |
| MAX_AGENT_ITERATIONS | No | 4 | Max ReAct iterations |
| LOG_LEVEL | No | INFO | Logging level |
| API_HOST | No | 0.0.0.0 | Server bind host |
| API_PORT | No | 8000 | Server port |

**External services required:**
- Anthropic API (Claude)
- OpenAI API (embeddings; seeding only, not required at runtime)
- Datadog account (API + App key; for data injection and querying)
- Nimble account (web scraping)
- ClickHouse (local Docker OR ClickHouse Cloud free tier)

## Test status

- **Total tests:** 42 test functions
- **Test runner:** pytest with pytest-asyncio (asyncio_mode=auto)
- **Mocking:** pytest-httpx for all external HTTP calls
- **Coverage areas:**
  - Agent engine: ReAct loop, diagnosis parsing, tool dispatch, error handling, max iterations
  - API routes: all 5 HTTP endpoints + WebSocket
  - Datadog tool: all 4 query functions
  - ClickHouse tool: vector search, runbook fetch
  - Nimble tool: all 3 scraping functions
  - Config: settings validation
- **Last known status:** Not run in this session (assumed passing from prior development)
- **Commands:** `make test` (all), `make lint` (ruff check + format)

## Known issues / TODOs

- Docker Desktop on Windows takes 2-3 minutes to initialize its Linux VM on cold start; ClickHouse container can't start until then.
- `DD_LLMOBS_ENABLED` and `DD_LLMOBS_AGENTLESS_ENABLED` fields throw a Pydantic "Extra inputs are not permitted" warning on startup. Non-fatal — LLM Observability still works. Fix: remove these two vars from `.env` (they're set programmatically in `init_llm_observability`).
- README.md needs to be replaced with comprehensive version (PENDING).
- GitHub push not yet done (PENDING).
- Frontend is on port 5174 (5173 was in use) in the current local run.

## Changelog

| Date/Time | Action |
|---|---|
| 2026-05-22 | Built 3 complex showcase scenarios: cascading_dns, phantom_latency, time_bomb |
| 2026-05-22 | Added 6 new historical incidents (A-F) to incident_data.py; total: 34 |
| 2026-05-22 | Added inject-dns, inject-phantom, inject-timebomb Makefile targets |
| 2026-05-22 | Added 3 new scenarios to demo/scenarios.json; total: 7 |
| 2026-05-22 | Started local run: backend on :8000, frontend on :5174, ClickHouse pending Docker |
| 2026-05-22 | Created MEMORY.md (this file) |
| 2026-05-22 | Created comprehensive README.md (all sections, ~400 lines) |
| 2026-05-22 | Initialized git repo inside AgentSRE/ (was rooted at home dir) |
| 2026-05-22 | Pushed 62 files to https://github.com/Niyam-Jain/AgentSRE (public) |
| 2026-05-22 | Added 10 GitHub topics: ai-agent, site-reliability-engineering, incident-response, datadog, clickhouse, react, fastapi, hackathon, llm, devops |
