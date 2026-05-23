# API Key Setup Guide

This guide walks you through obtaining every API key needed to run AgentSRE.
Total time: ~15-20 minutes.

---

## 1. Anthropic (Claude) — Required

Claude powers the agent's reasoning engine.

1. Go to [console.anthropic.com](https://console.anthropic.com/)
2. Sign up or log in.
3. Go to **Settings > API Keys**.
4. Click **Create Key**. Name it "agentsre".
5. Copy the key (starts with `sk-ant-`).
6. Paste into `.env` as `ANTHROPIC_API_KEY`.

**Cost:** Pay-as-you-go. A full investigation uses ~4,000-6,000 tokens (~$0.02-0.04 with Sonnet, less with Haiku for intermediate steps).

**Free tier:** New accounts get $5 in free credits.

---

## 2. OpenAI (Embeddings) — Required

Used only for generating vector embeddings for ClickHouse similarity search. Not used for reasoning.

1. Go to [platform.openai.com](https://platform.openai.com/)
2. Sign up or log in.
3. Go to **API Keys** (left sidebar).
4. Click **Create new secret key**. Name it "agentsre-embeddings".
5. Copy the key (starts with `sk-`).
6. Paste into `.env` as `OPENAI_API_KEY`.

**Cost:** `text-embedding-3-small` costs $0.02 per 1M tokens. Seeding 28 incidents costs < $0.001. Each investigation uses one embedding call (~$0.0001).

**Free tier:** New accounts get $5 in free credits.

---

## 3. Datadog — Required

The agent queries Datadog for live logs, traces, and metrics. Also used for LLM Observability tracing.

You need **two** keys: an API Key and an Application Key.

### API Key
1. Go to [app.datadoghq.com](https://app.datadoghq.com/)
2. Sign up for a free trial (14-day trial, no credit card needed).
3. Go to **Organization Settings > API Keys**.
4. Copy the default API key that is already created there.
5. Paste into `.env` as `DD_API_KEY`.

### Application Key
1. In the same settings area, go to **Organization Settings > Application Keys**.
2. Click **New Key**. Name it "agentsre".
3. Copy the key.
4. Paste into `.env` as `DD_APP_KEY`.

### DD_SITE
Check the URL in your browser after logging in — it tells you which site you are on:

| URL | DD_SITE value |
|-----|---------------|
| app.datadoghq.com | `datadoghq.com` (default) |
| app.datadoghq.eu | `datadoghq.eu` |
| us5.datadoghq.com | `us5.datadoghq.com` |

**Cost:** Free 14-day trial includes logs, APM, and LLM Observability.

**Hackathon note:** Datadog is a sponsor — they may provide extended trial credits at the event. Ask at check-in.

---

## 4. Nimble — Required

The agent uses Nimble to scrape GitHub issues, changelogs, and Stack Overflow in real time.

1. Go to [nimbleway.com](https://www.nimbleway.com/)
2. Sign up for an account.
3. After signing in, navigate to your dashboard or API settings.
4. Locate your API key.
5. Paste into `.env` as `NIMBLE_API_KEY`.

**Hackathon note:** Nimble is a sponsor — they will provide API access and credits at the event. Check with the Nimble team for the correct signup flow and any special endpoints.

**Auth format:** The codebase uses HTTP Basic auth with the API key as the username and an empty password. If Nimble's auth differs from this, update `_build_nimble_headers()` in `agentsre/tools/nimble_tool.py`.

---

## 5. ClickHouse — Local (no key needed) or Cloud

### Option A: Local Docker (recommended)

No API key needed. Start it with:

```bash
make db-up
```

The default `.env` values (`localhost:8123`, user `default`, empty password) work out of the box.

### Option B: ClickHouse Cloud (optional)

1. Go to [clickhouse.cloud](https://clickhouse.cloud/)
2. Sign up for a free tier account.
3. Create a new service and note the connection details.
4. Update `.env`:

```env
CLICKHOUSE_HOST=abc123.us-east-1.aws.clickhouse.cloud
CLICKHOUSE_PORT=8443
CLICKHOUSE_USER=default
CLICKHOUSE_PASSWORD=your_password_here
CLICKHOUSE_SECURE=true
```

**Recommendation:** Use local Docker for development. Switch to Cloud only if you need to demo without Docker running.

---

## Verification

After filling in your keys, verify each service works:

```bash
# 1. Start and test ClickHouse (local Docker)
make db-up
make db-shell
# Type: SELECT 1;  — should return 1

# 2. Seed ClickHouse (also tests your OpenAI key)
make seed
# Should print "Generating embedding 1/28..." and complete without errors

# 3. Test Datadog and Nimble connections
python scripts/test_tools.py
# Reports pass/fail for each API call

# 4. Run a full investigation (tests Anthropic key)
python scripts/test_agent.py latency
# Should complete with a printed diagnosis

# 5. Full end-to-end
make inject        # Push demo data to Datadog
# Wait ~2 minutes for logs to index in Datadog
make e2e           # Run investigation and validate all checks
```

**If a step fails, check:**
- Is the key pasted correctly? (no leading/trailing whitespace, no quotes around the value in `.env`)
- Is the service reachable? (try `curl https://api.anthropic.com` to verify network access)
- Is the free trial still active?

---

## Quick reference

| Service       | `.env` variable      | Where to get it                                     |
|---------------|----------------------|-----------------------------------------------------|
| Anthropic     | `ANTHROPIC_API_KEY`  | console.anthropic.com → Settings → API Keys         |
| OpenAI        | `OPENAI_API_KEY`     | platform.openai.com → API Keys                      |
| Datadog API   | `DD_API_KEY`         | app.datadoghq.com → Org Settings → API Keys         |
| Datadog App   | `DD_APP_KEY`         | app.datadoghq.com → Org Settings → Application Keys |
| Nimble        | `NIMBLE_API_KEY`     | nimbleway.com → Dashboard                           |
| ClickHouse    | `CLICKHOUSE_PASSWORD`| Only needed for ClickHouse Cloud (local = no password) |
