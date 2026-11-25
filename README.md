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
# Edit .env and choose a POSTGRES_PASSWORD
docker compose up -d --wait
```

This starts PostgreSQL 17 on `127.0.0.1:5433` (port 5433, so it does not clash with Part 1). On the
first start it creates `support_requests` and inserts the five sample rows from
[`sql/01_support_requests.sql`](sql/01_support_requests.sql). To reset to the sample data:
`docker compose down -v && docker compose up -d --wait`.

Connection URL for the Langflow SQL tool (store it as a Global Variable):

```
postgresql://support:<password>@localhost:5433/support_db
```

If Langflow runs in Docker, use `host.docker.internal` instead of `localhost`.

### Langflow

1. Start Langflow and open it in the browser.
2. Create the Global Variables: _TODO: list the names, e.g. the LLM API key, `SUPPORT_DB_URL`, Gmail credentials_.
3. Import [`flows/`](flows/)`support-multi-agent.json` (_TODO: export after building_).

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
docker-compose.yml             PostgreSQL for the SQL tool
examples/http-post.md          calling the flow over HTTP
scripts/check_flow_secrets.py  scan flow exports for secrets before committing
docs/screenshots/              screenshots used in this README
```
