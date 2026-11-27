# Jeen AI Solution: Multi-Agent Support Flow in Langflow (Part 2)

A Langflow multi-agent system that simulates a customer-support workflow. Three agents with separate
responsibilities route each request dynamically, query a PostgreSQL `support_requests` table through
an SQL tool, and send email through a Gmail tool, using only the agents and tools each request needs.

> **Status:** setup only. Sections marked _TODO_ are filled in as the flow is built.

## Contents

- [Agents](#agents)
- [Tools](#tools)
- [Routing](#routing)
- [Error handling](#error-handling)
- [Setup](#setup)
- [Running the flow](#running-the-flow)
- [Example conversation](#example-conversation)
- [Video](#video)
- [Project structure](#project-structure)

## Agents

| Agent | Responsibility | Tools |
|---|---|---|
| **Orchestrator** | Understands intent, routes to the right agent(s), decides which tools are needed, passes context forward | _TODO_ |
| **Analysis** | Retrieves data with the SQL tool, finds missing information, classifies the request, sets urgency, decides required actions | SQL Database |
| **Response** | Builds the final reply, summarizes findings, performs actions through tools, reports results and next steps | Gmail |

_TODO: flow diagram / screenshot (`docs/screenshots/`)._

## Tools

| Tool | Type | Used for |
|---|---|---|
| SQL Database | _TODO: built-in or custom_ | Reading `support_requests` |
| Gmail | _TODO: built-in or custom_ | Sending email to customers |

## Routing

Not every agent or tool runs for every message:

| Request type | Example | Agents | Tools |
|---|---|---|---|
| Greeting / small talk | "Hi there" | Orchestrator | none |
| General question, no data needed | "What can you help me with?" | _TODO_ | none |
| Data question | "What's the status of John Smith's request?" | Orchestrator → Analysis → Response | SQL |
| Email request | "Email Emma an update on her ticket" | _TODO_ | SQL (lookup) + Gmail |
| Unclear request | "Fix it" | Orchestrator | none (asks to clarify) |

_TODO: explain how the Orchestrator decides (prompt rules / router component)._

## Error handling

| Case | Behavior |
|---|---|
| Missing information | _TODO_ |
| Unclear request | _TODO_ |
| Data not found in the database | _TODO_ |
| Empty query results | _TODO_ |
| SQL tool error | _TODO_ |
| Email sending failure | _TODO_ |

## Setup

### Requirements

- Docker with Docker Compose (for PostgreSQL)
- Langflow: see the [installation guide](https://docs.langflow.org/get-started-installation)
- An LLM API key and Gmail credentials, stored as **Langflow Global Variables** (never in the flow)

### Database

```bash
cp .env.example .env        # Windows: Copy-Item .env.example .env
# Edit .env: choose POSTGRES_PASSWORD and SUPPORT_READONLY_PASSWORD
docker compose up -d --wait
```

This starts PostgreSQL 17 on `127.0.0.1:5433` (port 5433, so it does not clash with Part 1). On the
first start it creates `support_requests` and inserts the five sample rows from
[`sql/01_support_requests.sql`](sql/01_support_requests.sql), then creates the read-only role
`support_readonly` with [`sql/02_readonly_role.sh`](sql/02_readonly_role.sh). To reset to the sample data:
`docker compose down -v && docker compose up -d --wait`.

The Langflow SQL tool connects as `support_readonly`, which can only `SELECT` from `support_requests`
(read-only transactions, 5 s statement timeout). Whatever SQL the Analysis agent writes, it cannot change
data, so data safety does not rest on the prompt alone.

If your database volume was created before this role existed, add the role without resetting the data:

```bash
docker compose up -d --wait   # picks up SUPPORT_READONLY_PASSWORD
docker compose exec db bash /docker-entrypoint-initdb.d/02_readonly_role.sh
```

Connection URL for the Langflow SQL tool (store it as the `SUPPORT_DB_URL` Global Variable):

```
postgresql+psycopg://support_readonly:<SUPPORT_READONLY_PASSWORD>@127.0.0.1:5433/support_db
```

- `postgresql+psycopg` uses the psycopg 3 driver, which Langflow does not install by default
  (`uv pip install "psycopg[binary]"`).
- Use `127.0.0.1`, not `localhost`. On Windows `localhost` tries IPv6 `::1` first, which can stall
  because Docker publishes the port on `127.0.0.1` only.
- Langflow's SSRF protection blocks local database hosts. Allow only this one with
  `LANGFLOW_SSRF_ALLOWED_HOSTS=127.0.0.1` (already in `.env.example`).
- If Langflow runs in Docker, use `host.docker.internal` instead of `127.0.0.1` in both places.

### Langflow

Tested with **Langflow 1.13.4** on Python 3.13, installed with [uv](https://docs.astral.sh/uv/):

```bash
uv venv --python 3.13
uv pip install -r requirements.txt      # langflow==1.13.4 and the psycopg driver
uv run langflow run --env-file .env     # then open http://127.0.0.1:7860
```

`.env` (copied from [`.env.example`](.env.example)) configures Langflow:

| Setting | Purpose |
|---|---|
| `LANGFLOW_AUTO_LOGIN=false`, `LANGFLOW_SUPERUSER`, `LANGFLOW_SUPERUSER_PASSWORD` | the UI sign-in (auto-login is off by default since 1.13) |
| `LANGFLOW_CONFIG_DIR=.langflow` | keeps Langflow's database and logs in this folder (gitignored) |
| `LANGFLOW_COMPONENTS_PATH=components` | loads the custom **Gmail Sender** component ([`components/email/gmail_sender.py`](components/email/gmail_sender.py)) |
| `LANGFLOW_SSRF_ALLOWED_HOSTS=127.0.0.1` | lets the SQL Database component reach the local PostgreSQL |
| `LANGFLOW_VARIABLES_TO_GET_FROM_ENVIRONMENT` | imports the values below as Global Variables at startup |

#### Global Variables

The flow reads every credential from a Global Variable, so the exported JSON contains none. Fill these in
`.env` (they are imported at startup; empty values are skipped) or create them in
**Settings → Global Variables**:

| Name | Value |
|---|---|
| `GOOGLE_API_KEY` | Gemini API key (_TODO: confirm the provider after the spike_) |
| `SUPPORT_DB_URL` | `postgresql+psycopg://support_readonly:<password>@127.0.0.1:5433/support_db` |
| `GMAIL_ADDRESS` | the Gmail account that sends email |
| `GMAIL_APP_PASSWORD` | a 16-character [Google app password](https://myaccount.google.com/apppasswords) (needs 2-Step Verification) |
| `EMAIL_MODE` | `demo` (default): every email goes to `DEMO_REDIRECT_TO`; `live`: the real recipient |
| `DEMO_REDIRECT_TO` | the inbox that receives every email in demo mode |

Then import [`flows/`](flows/)`support-multi-agent.json` (_TODO: export after building_).

Before committing a flow export, check it for secrets:

```bash
python scripts/check_flow_secrets.py
```

## Running the flow

### Playground

_TODO: screenshot of a Playground run._

### HTTP POST

See [`examples/http-post.md`](examples/http-post.md). _TODO: paste a real request and response._

### Traces

_TODO: where to find Langflow Traces, and screenshots of Tool Input / Tool Output._

## Example conversation

_TODO: the 6–7 message conversation used in the video, with which agents and tools ran for each message._

| # | User message | Agents | Tools | Outcome |
|---|---|---|---|---|
| 1 | | | | |

## Video

_TODO: link (2–5 minutes). It must show the flow, the agent roles, a 6–7 message conversation, how
decisions are made, agents working together, tools being activated, a Trace walkthrough with Tool
Input/Output, a Playground run, and a successful HTTP POST run._

## Project structure

```
flows/                         Langflow flow export (JSON)
sql/01_support_requests.sql    table and sample data from the assignment
sql/02_readonly_role.sh        read-only role used by the Langflow SQL tool
components/email/gmail_sender.py  custom Gmail Sender component (SMTP, demo redirect)
tests/                         tests for the Gmail Sender (SMTP mocked)
requirements.txt               pinned Langflow and the PostgreSQL driver
docker-compose.yml             PostgreSQL for the SQL tool
examples/http-post.md          calling the flow over HTTP
scripts/check_flow_secrets.py  scan flow exports for secrets before committing
docs/screenshots/              screenshots used in this README
```
