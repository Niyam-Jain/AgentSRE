# AgentSRE — Autonomous Incident Investigation Agent

> When your production service breaks at 3am, AgentSRE investigates autonomously — pulling live observability data, searching historical incidents, scraping external context — and delivers a root cause diagnosis with a recommended fix in under 90 seconds.

Built for the [Agentic Engineering Hack](https://lu.ma/nycagenthack) by [tokens&](https://tokens.so) in NYC.

**Author:** [Niyam Jain](https://www.linkedin.com/in/niyamjain--/) | [GitHub](https://github.com/Niyam-Jain) | niyamjain2003@gmail.com

---

## The Problem

Modern production systems generate thousands of signals per minute — logs, traces, metrics, deployment events, health checks. When something breaks, an on-call engineer is jolted awake at 3am and immediately faces a wall of noise. They open five browser tabs: Datadog dashboards, a log explorer, a recent-deploys list, GitHub issues for the suspected dependency, and a past-incidents runbook. Each tool tells part of the story. None of them connects the dots.

The investigation process is brutally manual. The engineer has to remember which team deployed what service, recall a similar outage from eight months ago, cross-reference a changelog entry with an error signature, and form a hypothesis — all while the incident clock is ticking. A straightforward root cause can take 30-60 minutes to surface. Complex ones, where the root cause is in a completely different service than the one that fired the alert, can take hours.

Mean Time to Resolution (MTTR) is the key SRE metric, and it's dominated by investigation time, not fix time. Most fixes take minutes once the root cause is known. The bottleneck is the investigation itself — a fundamentally reasoning-intensive task that today is done entirely by hand.

---

## The Solution

AgentSRE receives an alert and autonomously runs a multi-step investigation using the **ReAct (Reason + Act)** pattern. It doesn't follow a fixed script — it forms hypotheses, gathers evidence, evaluates what it finds, and adapts its strategy. When it has enough evidence to be confident, it stops and delivers a structured diagnosis.

In a typical investigation, the agent:
- Queries Datadog for recent logs, APM traces, metrics trends, and deployment events
- Searches ClickHouse for similar historical incidents using vector similarity (cosineDistance on 1536-dim embeddings)
- Scrapes GitHub issues, release changelogs, and Stack Overflow via Nimble for external context on suspected dependencies
- Cross-references all three sources to find the thread that connects them
- Produces a root cause, confidence level, evidence chain, recommended fix, and list of similar past incidents — all in under 90 seconds

**Key differentiators:**
- **Truly autonomous** — not a chatbot wrapper. The agent plans, gathers, reasons, and adapts each iteration based on what it finds.
- **Multi-source investigation** — correlates internal observability (Datadog) with historical memory (ClickHouse) and external intelligence (Nimble). No single source has the full picture.
- **Fully observable** — every reasoning step and tool call is a traced span in Datadog LLM Observability. You can replay any investigation.
- **Fast and cheap** — typical investigation: 60-90 seconds, ~$0.03 per run. Haiku handles intermediate reasoning; Sonnet is reserved for final synthesis.

---

## Architecture

```
Incident Alert
      |
      v
+------------------------------------------+
|        AgentSRE Reasoning Engine          |
|  ReAct loop: hypothesize → investigate   |
|  → evaluate → conclude (max 4 iters)     |
|                                           |
|  Iterations 1-3: Claude Haiku 4.5        |
|  Iteration 4:    Claude Sonnet 4         |
+------------------------------------------+
       |                |               |
       v                v               v
+-----------+   +------------+   +-----------+
| Datadog   |   | ClickHouse |   |  Nimble   |
| API       |   | + OpenAI   |   | Web API   |
|           |   | Embeddings |   |           |
| • Logs    |   | • 34 past  |   | • GitHub  |
| • Traces  |   |   incidents|   |   issues  |
| • Metrics |   | • cosine   |   | • Release |
| • Deploys |   |   distance |   |   changelogs
+-----------+   | • runbooks |   | • Stack   |
                +------------+   |   Overflow|
                                 +-----------+
       |                |               |
       v                v               v
+------------------------------------------+
|       Evidence Aggregation &              |
|       Cross-referencing                   |
+------------------------------------------+
             |
             v
      Confident? --NO--> Re-plan (up to 4 iterations)
             |
            YES
             |
             v
+------------------------------------------+
|   Root Cause Analysis + Runbook           |
|   • Root cause (one sentence)             |
|   • Confidence (high / medium / low)      |
|   • Evidence chain (bullet list)          |
|   • Recommended fix (numbered steps)      |
|   • Similar past incidents (from CH)      |
+------------------------------------------+
             |
             v
+------------------------------------------+
|   Datadog LLM Observability               |
|   (full investigation trace as spans)     |
+------------------------------------------+
             |
             v
+------------------------------------------+
|   React Dashboard                         |
|   Live investigation timeline via WS      |
+------------------------------------------+
```

### Layer breakdown

**Alert ingestion** — Alerts enter via `POST /investigate` (arbitrary alerts) or `POST /demo/trigger` (pre-built demo scenarios). The agent starts immediately in a background task; the HTTP response returns the investigation ID without waiting.

**Reasoning engine** — The ReAct loop runs up to 4 iterations. Iterations 1–3 use Claude Haiku 4.5 (fast, cheap) for tool-routing decisions. Iteration 4 uses Claude Sonnet 4 (no tools, synthesis only) for the final diagnosis. A forcing message is injected on the penultimate iteration to signal Claude to converge.

**Datadog integration** — Four query functions: `search_logs` (POST /api/v2/logs/events/search), `get_traces` (POST /api/v2/spans/events/search), `query_metric` (GET /api/v1/query with avg aggregation), and `get_recent_deployments` (GET /api/v1/events across deployment sources). All use timeframe-aware queries.

**ClickHouse integration** — 34 historical incidents stored with 1536-dim vector embeddings generated by OpenAI text-embedding-3-small. The agent queries via `cosineDistance(embedding, query_vector)` ordered ascending (closer = more similar). Each incident has a linked runbook with resolution steps and CLI commands.

**Nimble integration** — Three scrapers: GitHub issues search (JSON API with HTML fallback on rate-limit), release changelog parsing (GitHub Releases API or Markdown CHANGELOG regex), and Stack Overflow advanced search. All route through Nimble's proxy for reliability and rate-limit bypass.

**Evidence aggregation** — The agent's prompt instructs it to explicitly cross-reference findings across sources. It looks for temporal correlation (deployment time vs. incident start), error signature matching (log messages vs. historical root causes), and external confirmation (GitHub issues vs. observed behavior).

**Diagnosis output** — Structured format parsed from Claude's final response: `ROOT CAUSE:`, `CONFIDENCE:`, `EVIDENCE:` (bullet list), `RECOMMENDED FIX:` (numbered steps), `SIMILAR PAST INCIDENTS:`. Stored as an `Investigation` object with full step history.

**LLM Observability** — Every investigation is wrapped in a root `agentsre.investigation` span. Each iteration, tool call, and tool result becomes a child span. Tags include `alert.service`, `alert.metric`, `diagnosis.confidence`, and `investigation.iterations`. Available in Datadog → LLM Observability.

**Frontend** — React 19 dashboard with a WebSocket connection for live streaming. Each reasoning step and tool call appears in real time as it happens. On disconnect, falls back to polling `GET /investigation/{id}` every 2 seconds. Step deduplication prevents replay artifacts on reconnect.

---

## Sponsor Usage

| Sponsor | Role in AgentSRE | How it's used |
|---|---|---|
| **Datadog** | Live observability + full agent tracing | Queries Logs v2, APM Traces, Metrics, and Events APIs for real-time incident data. The entire agent pipeline is instrumented with Datadog LLM Observability — every tool call and reasoning step is a traced span you can inspect and replay. |
| **ClickHouse** | Historical incident memory with vector search | Stores 34 past incidents with 1536-dim OpenAI embeddings. The agent searches via `cosineDistance` for semantically similar past failures. ClickHouse handles both analytical queries and vector similarity in a single system — no separate vector database needed. |
| **Nimble** | External web intelligence | Scrapes GitHub issues, release changelogs, and Stack Overflow via Nimble's Web API. Gives the agent real-time context about upstream dependency bugs and community-known solutions that aren't in any internal system. |
| **Anthropic** | Agent reasoning | Claude Haiku 4.5 drives fast intermediate reasoning (tool selection, evidence evaluation). Claude Sonnet 4 synthesizes the final diagnosis. The ReAct pattern gives the agent genuine autonomy — it adapts its investigation path based on what it finds. |

---

## Demo Scenarios

### Standard scenarios

| # | ID | Alert | What the agent finds |
|---|---|---|---|
| 1 | `db_driver_regression` | payment-service p99 > 5,200ms | pg-driver v4.2.1 connection pool leak; deployed 35 min ago |
| 2 | `cert_expiry` | auth-service error rate > 45% | TLS certificate expired; similar incident 4 months ago |
| 3 | `rate_limit` | api-gateway 429 count > 342 | Payment processor silently lowered rate limits |
| 4 | `memory_leak` | search-service memory > 94.5% | Unbounded LRU cache with no eviction policy |

### Showcase scenarios (complex, multi-layered)

| # | ID | Alert | Why it's hard |
|---|---|---|---|
| 5 | `cascading_dns` | notification-service email error rate 78% | Root cause is in **search-service**, not notification-service. The agent must do cross-service correlation: search-service reindex → CoreDNS overload → DNS resolution failures → email timeouts. The word "DNS" never appears in the alert. |
| 6 | `phantom_latency` | payment-service p99 > 1,800ms | **No errors. No deploys.** Pure latency degradation over 3 hours. The agent must notice the silence (cache misses, not failures), trace Redis evictions, and find that order-service enabled a feature flag that bloated cache entries. |
| 7 | `time_bomb` | auth-service 403 rate 43% | The causal deployment is **4 hours old**. Everything looked fine for 4 hours (JWT grace period). The agent must search beyond the default 1-hour window to find the key rotation, then understand delayed causality. |

---

## Tech Stack

**Backend**
- Python 3.11+
- FastAPI 0.115+ (REST API + WebSocket server)
- Anthropic Python SDK — Claude Haiku 4.5 (intermediate reasoning) + Claude Sonnet 4 (final synthesis)
- clickhouse-connect 0.7+ (ClickHouse client)
- httpx 0.27+ (async HTTP for Datadog and Nimble APIs)
- ddtrace 2.10+ (Datadog APM + LLM Observability)
- Pydantic 2.9+ (data validation and settings management)
- OpenAI SDK 1.50+ (text-embedding-3-small, 1536 dimensions)

**Database**
- ClickHouse (Cloud free tier or local Docker) — incident history with cosineDistance vector search

**External APIs**
- Datadog API (Logs v2, APM Traces v2, Metrics v1, Events v1)
- Nimble Web API (web scraping and structured data extraction)
- Anthropic API (Claude Haiku 4.5 + Sonnet 4)
- OpenAI API (embeddings only, seeding phase)

**Frontend**
- React 19 (Vite)
- Tailwind CSS 4
- WebSocket for live investigation streaming (HTTP polling fallback)

---

## Project Structure

```
AgentSRE/
├── agentsre/                    # Python package
│   ├── api/
│   │   ├── main.py              # FastAPI app, CORS, lifespan, health endpoint
│   │   ├── routes.py            # All endpoints + WebSocket
│   │   ├── models.py            # Pydantic request/response schemas
│   │   └── dependencies.py      # DI: get_settings()
│   ├── agent/
│   │   ├── engine.py            # ReAct loop, model switching, parallel dispatch
│   │   ├── dispatcher.py        # 9-tool routing + LLMObs span tracing
│   │   └── prompts.py           # SYSTEM_PROMPT, TOOL_DEFINITIONS, alert formatter
│   ├── tools/
│   │   ├── datadog_tool.py      # 4 Datadog query functions + LLMObs init
│   │   ├── clickhouse_tool.py   # Vector similarity search + runbook fetch
│   │   ├── nimble_tool.py       # GitHub issues, changelog, Stack Overflow
│   │   └── embeddings.py        # OpenAI embedding wrappers (async + sync)
│   ├── schemas/
│   │   └── tables.py            # ClickHouse DDL (incidents + runbooks)
│   └── config.py                # Settings class (20 fields, Pydantic Settings)
│
├── scripts/
│   ├── inject_incident.py       # Synthetic Datadog data injection (7 scenarios)
│   ├── incident_data.py         # 34 seed incidents + runbook generator
│   ├── seed_clickhouse.py       # Seeds ClickHouse with incidents + embeddings
│   ├── test_e2e.py              # End-to-end investigation test
│   └── test_tools.py            # Tool module smoke tests
│
├── tests/
│   ├── test_agent/test_engine.py      # ReAct loop, diagnosis parsing, error handling
│   ├── test_api/test_routes.py        # All HTTP endpoints + WebSocket
│   └── test_tools/
│       ├── test_clickhouse_tool.py    # Vector search, runbook fetch
│       ├── test_datadog_tool.py       # Logs, traces, metrics, deployments
│       └── test_nimble_tool.py        # GitHub, changelog, Stack Overflow
│
├── frontend/
│   └── src/
│       ├── App.jsx                    # Main container, state machine
│       ├── components/
│       │   ├── TriggerButton.jsx      # Scenario selector + trigger
│       │   ├── InvestigationTimeline.jsx  # Live step stream
│       │   ├── DiagnosisCard.jsx      # Root cause, evidence, fix
│       │   ├── StepCard.jsx           # Individual step rendering
│       │   └── StatsBar.jsx           # Iterations, duration, tokens
│       └── hooks/useInvestigation.js  # WS + polling + deduplication
│
├── demo/scenarios.json          # 7 scenario definitions with alert payloads
├── docker-compose.yml           # ClickHouse local dev
├── Makefile                     # All dev commands
├── pyproject.toml               # Python project config + dependencies
├── .env.example                 # All env vars with descriptions
└── MEMORY.md                    # Project memory (state, decisions, changelog)
```

---

## Quick Start

### Prerequisites
- Python 3.11+
- Node.js 18+
- Docker Desktop (for local ClickHouse) OR a [ClickHouse Cloud](https://clickhouse.cloud) free trial account
- API keys: Anthropic, OpenAI, Datadog (API key + App key), Nimble

### 1. Clone and install

```bash
git clone https://github.com/Niyam-Jain/AgentSRE.git
cd AgentSRE

# Install Python dependencies
pip install -e ".[dev]"

# Install frontend dependencies
cd frontend && npm install && cd ..
```

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env and fill in your API keys
```

Required keys: `ANTHROPIC_API_KEY`, `DD_API_KEY`, `DD_APP_KEY`, `NIMBLE_API_KEY`, `OPENAI_API_KEY` (for seeding).

### 3. Start ClickHouse and seed the incident database

```bash
# Option A: Local Docker
make db-up

# Option B: ClickHouse Cloud — set these in .env:
# CLICKHOUSE_HOST=<your-host>.clickhouse.cloud
# CLICKHOUSE_PORT=8443
# CLICKHOUSE_SECURE=true
# CLICKHOUSE_PASSWORD=<your-password>

# Seed with 34 incidents + vector embeddings (~30-60 seconds)
make seed
```

### 4. Run the project

```bash
# Terminal 1: Backend (http://localhost:8000)
make dev

# Terminal 2: Frontend (http://localhost:5173)
make frontend
```

### 5. Inject demo data and investigate

```bash
# Inject synthetic incident data into Datadog
make inject                    # db_driver_regression (default)
make inject-dns                # cascading DNS failure
make inject-phantom            # phantom latency (no errors, no deploys)
make inject-timebomb           # delayed JWT key rotation

# Wait ~2 minutes for Datadog to index logs, then:
# Open http://localhost:5173, select a scenario, click "Trigger Incident"
```

---

## How It Works

Here's exactly what happens when you trigger an investigation:

1. **Alert received** — Frontend POSTs to `POST /demo/trigger`. Backend loads the scenario, extracts the alert payload, starts a background task, and returns the `investigation_id` immediately.

2. **WebSocket opened** — Frontend connects to `WS /ws/investigation/{id}`. Existing steps replay instantly; new steps stream live.

3. **Iteration 1 (Haiku)** — Agent sees the alert (service, metric, value, threshold) and calls `search_logs` + `query_metric` in parallel. Finds error signatures and confirms the metric trend.

4. **Iteration 2 (Haiku)** — Based on log content, agent calls `search_similar_incidents` (ClickHouse vector search) and `get_recent_deployments` (Datadog Events). Looks for temporal correlation between deployments and incident onset.

5. **Iteration 3 (Haiku)** — Agent uses Nimble to `scrape_github_issues` or `scrape_changelog` for the suspected dependency. Finds external confirmation (known bug, breaking change, community report).

6. **Iteration 4 (Sonnet)** — No more tools. Agent synthesizes all evidence into a structured diagnosis: root cause, confidence, evidence chain, numbered fix, similar past incidents.

7. **Diagnosis rendered** — Broadcast via WebSocket. Frontend animates the `DiagnosisCard`. Full investigation trace is in Datadog LLM Observability.

---

## API Reference

### `POST /investigate`
Start an investigation from an arbitrary alert.
```json
// Request
{
  "service": "payment-service",
  "metric": "trace.fastapi.request.duration.by.service.99p",
  "value": 5200,
  "threshold": 2000
}

// Response
{
  "investigation_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "running",
  "message": "Investigation started"
}
```

### `GET /investigation/{investigation_id}`
Get investigation status and full results.
```json
{
  "id": "550e8400-...",
  "status": "complete",
  "steps": [
    {"type": "reasoning", "content": "The alert shows p99 at 5200ms...", "duration_ms": 1240},
    {"type": "tool_call", "tool_name": "search_logs", "tool_input": {...}, "duration_ms": 380}
  ],
  "diagnosis": {
    "root_cause": "pg-driver v4.2.1 connection pool leak...",
    "confidence": "high",
    "evidence": ["Logs show 'connection pool exhausted'", "Deployment 35 min ago matches onset"],
    "recommended_fix": ["1. Roll back pg-driver to v4.1.9", "2. Monitor p99 latency recovery"],
    "similar_incidents": ["pg-driver connection pool leak (21 days ago)"]
  },
  "iterations_used": 3
}
```

### `WS /ws/investigation/{investigation_id}`
Stream live investigation steps.
```json
{"type": "step", "step": {"type": "reasoning", "content": "...", "timestamp": "..."}}
{"type": "complete", "diagnosis": {...}, "iterations_used": 3}
{"type": "ping", "investigation_id": "..."}
```

### `POST /demo/trigger`
Trigger a pre-built demo scenario.
```json
{"scenario": "cascading_dns"}
// → {"investigation_id": "...", "status": "running", "message": "Investigation started"}
```

### `GET /scenarios`
List all 7 available demo scenarios with their alert payloads.

### `GET /health`
```json
{"status": "ok", "service": "agentsre"}
```

---

## Testing

```bash
make test          # Run all 42 tests
make lint          # Ruff check + format
```

All external APIs (Anthropic, Datadog, ClickHouse, Nimble, OpenAI) are mocked via `pytest-httpx`.

| Test file | What's tested |
|---|---|
| `test_engine.py` | ReAct loop, model switching, parallel dispatch, diagnosis parsing, error handling |
| `test_routes.py` | All 5 HTTP endpoints, WebSocket streaming |
| `test_datadog_tool.py` | search_logs, get_traces, query_metric, get_recent_deployments |
| `test_clickhouse_tool.py` | Vector similarity search, runbook fetch |
| `test_nimble_tool.py` | GitHub issues (JSON + HTML fallback), changelog, Stack Overflow |
| `test_config.py` | Settings validation and defaults |

---

## Configuration Reference

| Variable | Required | Default | Description |
|---|---|---|---|
| `ANTHROPIC_API_KEY` | **Yes** | — | Claude API key |
| `CLAUDE_MODEL` | No | `claude-sonnet-4-20250514` | Final synthesis model |
| `CLAUDE_FAST_MODEL` | No | `claude-haiku-4-5-20251001` | Intermediate reasoning model |
| `OPENAI_API_KEY` | **Yes** | — | OpenAI key (embeddings only) |
| `EMBEDDING_MODEL` | No | `text-embedding-3-small` | Embedding model (1536 dims) |
| `DD_API_KEY` | **Yes** | — | Datadog API key |
| `DD_APP_KEY` | **Yes** | — | Datadog Application key |
| `DD_SITE` | No | `datadoghq.com` | Datadog site domain |
| `DD_LLMOBS_ML_APP` | No | `agentsre` | LLM Observability app name |
| `NIMBLE_API_KEY` | **Yes** | — | Nimble Web API key |
| `NIMBLE_BASE_URL` | No | `https://api.webit.live/api/v1/realtime/web` | Nimble endpoint |
| `CLICKHOUSE_HOST` | No | `localhost` | ClickHouse host |
| `CLICKHOUSE_PORT` | No | `8123` | ClickHouse HTTP port |
| `CLICKHOUSE_USER` | No | `default` | ClickHouse user |
| `CLICKHOUSE_PASSWORD` | No | `""` | ClickHouse password |
| `CLICKHOUSE_DATABASE` | No | `agentsre` | ClickHouse database name |
| `CLICKHOUSE_SECURE` | No | `false` | TLS (set `true` for Cloud) |
| `MAX_AGENT_ITERATIONS` | No | `4` | Max ReAct iterations |
| `LOG_LEVEL` | No | `INFO` | Server log level |
| `API_HOST` | No | `0.0.0.0` | Bind host |
| `API_PORT` | No | `8000` | Server port |

---

## Key Design Decisions

1. **ReAct over fixed pipeline** — A fixed investigation sequence assumes you know in advance which tools matter. AgentSRE doesn't. The cascading DNS scenario fires on notification-service but the root cause is in search-service. A fixed pipeline would never look there.

2. **Haiku for intermediate, Sonnet for synthesis** — Tool-routing decisions ("should I check logs or deployments first?") don't need full reasoning power. Haiku is ~3x faster and ~10x cheaper. Sonnet is reserved for the final diagnosis where output quality directly impacts the recommendation.

3. **Direct Datadog API over MCP** — Simpler to implement, straightforward to mock in tests, same data. MCP adds protocol overhead with no benefit for this use case.

4. **ClickHouse for vector search** — Handles both structured analytical queries and `cosineDistance` vector similarity in a single system. No separate Pinecone or Weaviate needed. The free ClickHouse Cloud tier is sufficient.

5. **Parallel tool execution via `asyncio.gather`** — When Claude requests multiple tool calls in one turn (common in early iterations), all run concurrently. Saves 3-5 seconds per iteration.

6. **WebSocket with HTTP polling fallback** — Real-time streaming makes the demo compelling. 2-second polling fallback ensures completion even when WebSocket connections drop.

7. **Tool results capped at 5000 chars** — Prevents context exhaustion when Datadog returns large log dumps. Keeps token cost predictable at ~$0.03/investigation.

8. **Three showcase scenarios** — Standard scenarios demo the happy path. The 3 showcase scenarios demonstrate what makes this hard: cross-service correlation (cascading DNS), reasoning under ambiguity (phantom latency), and temporal reasoning beyond the default 1-hour window (time bomb).

---

## Performance

| Metric | Typical value |
|---|---|
| Investigation duration | 60–90 seconds |
| Iterations per investigation | 3–4 |
| Tool calls per investigation | 6–8 |
| Tokens per investigation | 4,000–6,000 |
| Estimated cost per investigation | ~$0.03 |
| ClickHouse vector search latency | < 100ms |
| WebSocket step delivery latency | < 50ms |

---

## Future Improvements

1. **Automated remediation** — Execute the fix, not just diagnose it. The runbook steps already exist; the next step is running them (rollback a deployment, restart a pod, clear a cache).
2. **Multi-incident correlation** — Detect that three simultaneous alerts are the same root cause. The vector search infrastructure already supports this; it needs a correlation layer.
3. **Learning loop** — Feed investigation results back into ClickHouse automatically. Every successful diagnosis becomes a new historical incident, improving future searches.
4. **Slack/PagerDuty integration** — Trigger investigations directly from real alerting tools via webhook.
5. **Custom tool plugins** — Let teams add their own data sources (internal wikis, Jira, custom metrics) via a plugin interface. The dispatcher already supports this pattern.

---

## License

MIT License — see [LICENSE](LICENSE) for details.

---

## Acknowledgments

Built for the **Agentic Engineering Hack** by [tokens&](https://tokens.so) in NYC.

Thanks to the sponsor teams at **Datadog**, **ClickHouse**, and **Nimble** for building tools that make autonomous agents like this possible.

The ReAct reasoning pattern is based on [ReAct: Synergizing Reasoning and Acting in Language Models](https://arxiv.org/abs/2210.03629) (Yao et al., 2022).
