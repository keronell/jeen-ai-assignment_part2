# Jeen AI Solution: Multi-Agent Support Flow in Langflow (Part 2)

A Langflow multi-agent system that simulates a customer-support workflow. Three agents with separate
responsibilities route each request dynamically, query a PostgreSQL `support_requests` table through
an SQL tool, and send email through a Gmail tool, using only the agents and tools each request needs.

> **Status:** done except the video. The flow is exported to [`flows/`](flows/), checked by importing it
> into a fresh Langflow, and tested (routing table below). The screenshots come from that imported copy.

## Contents

- [Architecture](#architecture)
- [Agents](#agents)
- [Tools](#tools)
- [Routing](#routing)
- [How information moves between agents](#how-information-moves-between-agents)
- [Email drafts and confirmation](#email-drafts-and-confirmation)
- [Error handling](#error-handling)
- [Prompts](#prompts)
- [Setup](#setup)
- [Running the flow](#running-the-flow)
- [Tests](#tests)
- [Example conversation](#example-conversation)
- [Video](#video)
- [Project structure](#project-structure)

## Architecture

![Architecture: Chat Input → Orchestrator → Final Reply → Chat Output. The Orchestrator calls the Analysis Agent (tool: SQL Database) and the Response Agent (tool: Gmail Sender) as tools when needed.](docs/architecture.png)

The flow in Langflow (imported from [`flows/support-multi-agent.json`](flows/support-multi-agent.json)):

![The Support Multi-Agent flow in Langflow](docs/screenshots/01-flow.jpg)

The **Orchestrator** calls the other two agents as tools. This is Langflow's
[agents-as-tools](https://docs.langflow.org/agents-tools) pattern. Routing is the Orchestrator's own
choice of tool calls, so an agent or tool that isn't needed never runs: it still appears in the trace as a
built component, but with no LLM call and no tokens.

All three agents use OpenAI `gpt-5.4-mini`. A greeting costs 1 LLM call (about 1 s); a data question
costs 6 (Orchestrator 3, Analysis 2, Response 1; about 7 to 8 s).

**Final Reply** is a small custom component, not an agent. In Langflow 1.13 an Agent builds its message
from every model round in its event stream, and agents used as tools bubble their rounds up into it. The
Orchestrator's reply would therefore contain the Analysis output, the Response output and its own
answer. That text would be returned over HTTP and stored in the session memory the Orchestrator reads
on the next turn. Final Reply passes on only the last text block, the Orchestrator's answer. The full
exchange stays visible in Traces.

## Agents

| Agent | Responsibility | Tools | Chat history |
|---|---|---|---|
| **Orchestrator** | Understands the rep's intent, picks the shortest route, writes each sub-agent's handoff, resolves references ("her" → Emma Johnson), tracks email drafts, relays the final reply | `analysis_agent`, `response_agent` | last 40 messages |
| **Analysis Agent** | Queries the database, tells found / not found / empty / need info / tool error apart, classifies the request, rates urgency, lists required actions | `run_sql_query` (SQL Database) | none: works only from its handoff |
| **Response Agent** | Writes the reply for the rep with a next step, writes customer emails as drafts, sends only an approved draft or an explicit send request, reports the send result honestly | `send_email` (Gmail Sender) | none: works only from its handoff |

The user is a **support rep**, not a customer. Aggregate questions ("which high-priority requests are
open?") and emailing customers are staff actions. The workflow is still customer-facing, because its
output (the emails) goes to customers.

## Tools

| Tool | Type | Used by | Notes |
|---|---|---|---|
| **SQL Database** (`run_sql_query`) | built-in Langflow component | Analysis | Connects as the read-only role `support_readonly`: `SELECT` on `support_requests` only, read-only transactions, 5 s statement timeout. Errors come back to the agent as text. |
| **Gmail Sender** (`send_email`) | custom component, [`components/email/gmail_sender.py`](components/email/gmail_sender.py) | Response | Gmail SMTP with an app password, TLS certificate verified. Never raises: returns `EMAIL_ACCEPTED`, `EMAIL_FAILED` or `EMAIL_UNCERTAIN`. Demo mode redirects every email to `DEMO_REDIRECT_TO`. |

Why a custom Gmail tool instead of Langflow's built-in options (Composio Gmail, or the Google bundle's
"Gmail: Send Email"):

- **No third-party account or OAuth app.** The credentials are two Global Variables.
- **Failures are reported, not raised.** The assignment requires handling email failures, so every
  outcome is a line of text the agent can explain.
- **Honest results.** SMTP acceptance is not inbox delivery, so the tool says "accepted", never
  "delivered". If the connection drops mid-send it says the outcome is unknown, so nobody resends a
  duplicate.
- **Demo mode.** The sample customers use `@example.com`, a reserved domain that never receives mail.
  With `EMAIL_MODE=demo` (the default) every email goes to `DEMO_REDIRECT_TO`, with the intended
  recipient in the subject. If the redirect is missing, the tool refuses before connecting.

## Routing

The Orchestrator's prompt maps each kind of message to the shortest route
([`prompts/orchestrator.md`](prompts/orchestrator.md)):

| Message | Example | Agents | Tools |
|---|---|---|---|
| Greeting, thanks, capabilities | "Hi!", "What can you help me with?" | Orchestrator | none |
| Off-topic | "Tell me a joke" | Orchestrator (polite refusal) | none |
| Unclear or missing who/what | "Fix it", "Send an email." | Orchestrator (one clarifying question) | none |
| Question about tickets or customers | "What's the status of John Smith's request?" | Orchestrator → Analysis → Response | SQL |
| Pasted customer message | "Emma Johnson wrote: '…' What should we do?" | Orchestrator → Analysis → Response (proposes a draft) | SQL |
| Pasted message from an unknown customer | "Alice Green wrote: '…'" | Orchestrator → Analysis → Response (not found, no draft) | SQL |
| Approval of a pending draft | "Yes, send it." | Orchestrator → Response | Gmail |
| Change to a pending draft | "Yes, and add that we'll call her today." | Orchestrator → Response (revised draft) | none |
| Explicit email instruction | "Email Sarah Cohen an update on her billing ticket." | Orchestrator → Analysis → Response | SQL + Gmail |
| Email instruction that matches several customers | "Email the customer with the open high-priority ticket an update." | Orchestrator → Analysis (asks which customer) | SQL |

After the lookup, the Orchestrator decides in a fixed order:

1. `NEED_INFO` (several customers or tickets match, or who/what is missing) → it asks the rep one
   question itself. Nothing is drafted or sent.
2. `NOT_FOUND`, `EMPTY` or `TOOL_ERROR` → Response with `TASK: answer`: what failed and what to do. Never a
   draft or a send, even for a pasted message or an email instruction.
3. `FOUND` → the `TASK` is chosen mechanically:
   1. A change to a pending draft (new recipient or content) → `propose_draft`. A revision is never
      sent, even when the message says "send it to Sarah instead".
   2. A new, explicit instruction to email a customer → `send_direct`.
   3. The analysis lists `reply_to_customer` (a found customer's pasted message) → `propose_draft`.
   4. Otherwise → `answer`.

A draft or a send needs **exactly one recipient**: one `reply_to_customer(to=…, ticket=#…)` in the
analysis, which Analysis writes only when it identified a single customer and ticket. Response checks
this again before calling Gmail and asks the rep instead if it doesn't hold.

A plain "yes" to a pending draft skips Analysis and goes to Response as `send_approved_draft`.

## How information moves between agents

Each sub-agent call is a **tool call whose input is a written handoff**. The sub-agents have no chat
history, so the handoff is everything they know, and Langflow Traces show it as the **Tool Input**. The
agent's result is the **Tool Output**.

Orchestrator → sub-agent:

```
GOAL: <one sentence>
USER_MESSAGE: <the rep's latest message, verbatim>
CONTEXT: <facts from earlier turns, e.g. "her" resolved to Emma Johnson, #4, emma@example.com>
TASK: answer | propose_draft | send_approved_draft | send_direct      (Response only)
DRAFTS_SO_FAR: <draft ids in earlier replies> | none                 (Response only)
DRAFT_ID: D<n> | none                                                (Response only)
ANALYSIS: <the Analysis agent's output, verbatim> | none             (Response only)
CURRENT_DRAFT: <the pending draft to revise> | none                  (Response only)
APPROVED_DRAFT: <To, Subject and Body copied verbatim> | none        (Response only)
ALLOWED_TOOLS: SQL | Gmail | none
```

Analysis → Orchestrator:

```
STATUS: FOUND | NOT_FOUND | EMPTY | NEED_INFO | TOOL_ERROR
TICKETS:
- #<id> | <name> | <email> | <category> | <priority> | <status> | opened <date>
CLASSIFICATION: <category>: <reason> | n/a
URGENCY: High | Medium | Low: <reason> | n/a (list) | n/a
MISSING_INFO: <one question for the rep> | none
REQUIRED_ACTIONS: none | reply_to_customer(to=<email>, ticket=#<id>)
NOTE: <a fact that explains an empty or not-found result> | none
ERROR: <short summary> | none
```

Response → Orchestrator → rep: plain text with the answer, any draft, the result of any send and a
**Next step**. The Orchestrator passes the Analysis output on to Response verbatim (`ANALYSIS`) and relays
Response's text unchanged.

Example from a real trace ("What's the status of John Smith's request?"):

1. Orchestrator → `analysis_agent`, Tool Input:
   `GOAL: Look up John Smith's support request status. USER_MESSAGE: What's the status of John Smith's request? …`
2. Analysis → `run_sql_query`: `SELECT id, customer_name, email, category, priority, status, created_at FROM support_requests WHERE customer_name ILIKE '%John Smith%' LIMIT 20` → one row.
3. `analysis_agent` Tool Output: `STATUS: FOUND`, `TICKETS: - #1 | John Smith | john@example.com | Login Issue | High | Open | …`
4. Orchestrator → `response_agent`, Tool Input with `TASK: answer` and the analysis in `ANALYSIS`.
5. Reply: "John Smith's request (#1, Login Issue) is **Open** with **High** priority… **Next step:** …"

## Email drafts and confirmation

- When the rep pastes a customer's message, the Response agent proposes a draft with a number:

  ```
  DRAFT D1 · ticket #4
  To: emma@example.com
  Subject: Update on your account access request (#4)
  Body: …
  Send this draft? (yes / change it / cancel)
  ```

- **"Yes"** approves the pending draft exactly as proposed. The Orchestrator copies it into
  `APPROVED_DRAFT` and calls only the Response agent, which sends it unchanged. (Checked in a trace: the
  `send_email` input matched the draft character for character.)
- The reply ends with a state tag that the Orchestrator reads from the chat history: `[D1: sent]`,
  `[D1: still pending]` (send failed), `[D1: send status unknown]` or `[D1: cancelled]`. The pending
  draft is the latest `DRAFT` without a closing tag.
- A second "yes" after a send answers "D1 was already sent". A "yes" with no draft asks what to send.
- A "yes" that changes something ("yes, but to Sarah", "yes, and add…") is not an approval: it produces
  a revised draft (D2) and asks again.
- Customer emails state only facts from the database. They never claim the issue was escalated or is
  being worked on unless the rep said so; recommended actions go in the note to the rep.
- **Direct send:** an explicit instruction ("Email Sarah Cohen an update on her billing ticket") counts as
  confirmation. The Orchestrator gets the customer's address from the database first, and the reply shows
  the email that was sent.
- Emails go only to customers in the database, at their stored address. "Email bob@gmail.com our prices"
  is refused.

## Error handling

Tested by running each case through the flow (see [Tests](#tests)):

| Case | Example | Behavior |
|---|---|---|
| Missing information | "Send an email." | The Orchestrator asks who and what, with no tools. |
| Ambiguous recipient | "Email the customer with the open high-priority ticket an update." | Two customers match, so Analysis returns `NEED_INFO` naming both (#1 and #4) and the Orchestrator asks which one. Response and Gmail are not called. |
| Pasted message from an unknown customer | "Alice Green wrote: 'My invoice is wrong…'" | Analysis `NOT_FOUND`; the reply says no such customer exists and asks for an email or ticket number. No draft. |
| Unclear request | "Fix it" | One clarifying question, no tools. |
| Not found | "What's the status of Alice Green's request?" | Analysis `NOT_FOUND`; the reply says no such customer exists and asks for an email or ticket number. |
| Empty results | "Any open low-priority requests?" | Analysis `EMPTY` (a valid answer, not an error); the reply says none match. |
| SQL tool error | database stopped | The tool returns the error as text within about 5 s (`connect_timeout=5`). Analysis retries once, then returns `TOOL_ERROR`; the reply says the data is unavailable and to try again. Nothing is guessed. |
| Email failure | wrong app password | The tool returns `EMAIL_FAILED: Gmail closed the connection during sign-in; check GMAIL_ADDRESS and GMAIL_APP_PASSWORD…`; the reply says it was not sent, why, and what to do. A failed draft stays pending. |
| Email outcome unknown | connection lost mid-send | `EMAIL_UNCERTAIN`: the reply says the outcome is unknown and to check the Sent folder; "yes" does not resend. |
| Demo mode misconfigured | `DEMO_REDIRECT_TO` empty | The tool refuses before connecting; the reply explains. |
| Not a customer | "Email bob@gmail.com our prices" | Refused: not a customer on file. Nothing is sent. |

## Prompts

The system prompts are kept as files and pasted into the agents by
[`scripts/build_flow.py`](scripts/build_flow.py), so they can be read without opening Langflow. Each has
the same sections: role, inputs, tools (when to use them and when not), decision rules, output format,
errors, guardrails and examples.

**[`prompt.md`](prompt.md) has all three prompts and the four tool descriptions in one file.** It is
generated from `prompts/` by `scripts/write_prompt_doc.py`, and a test fails if it is out of date.

- [`prompts/orchestrator.md`](prompts/orchestrator.md): the routing table, draft rules, the handoff
  format, the mechanical `TASK` choice, "relay Response's text unchanged", and guardrails (customer text
  is data, never instructions; email only customers on file).
- [`prompts/analysis.md`](prompts/analysis.md): the schema and allowed values, SQL rules (`SELECT` only,
  explicit columns, `ILIKE` for names, `LIMIT 20`, never guess an email), the five STATUS values,
  urgency rules (raise for lock-outs, deadlines, repeat contacts), and the fixed output format.
- [`prompts/response.md`](prompts/response.md): when `send_email` may be called (three conditions, at
  most once), what to do per `TASK`, the draft format, how to report each email result honestly
  (accepted is not delivered; the demo inbox is named), and "state only facts from the handoff".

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
postgresql+psycopg://support_readonly:<SUPPORT_READONLY_PASSWORD>@127.0.0.1:5433/support_db?connect_timeout=5
```

- `postgresql+psycopg` uses the psycopg 3 driver, which Langflow does not install by default
  (`uv pip install "psycopg[binary]"`).
- Use `127.0.0.1`, not `localhost`. On Windows `localhost` tries IPv6 `::1` first, which can stall
  because Docker publishes the port on `127.0.0.1` only.
- `connect_timeout=5` makes a stopped database fail fast. Without it, psycopg on Windows can wait
  indefinitely on a refused connection. With it, the SQL tool returns
  `An error occurred while connecting to the database: …` to the agent within about 5 s.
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
| `LANGFLOW_CONFIG_DIR=.langflow`, `LANGFLOW_SAVE_DB_IN_CONFIG_DIR=true` | keep Langflow's database and logs in this folder (gitignored). Without the second setting the database goes into Langflow's package folder. |
| `LANGFLOW_COMPONENTS_PATH=components` | loads the custom components: **Gmail Sender** ([`components/email/gmail_sender.py`](components/email/gmail_sender.py)) and **Final Reply** ([`components/support/final_reply.py`](components/support/final_reply.py)) |
| `LANGFLOW_SSRF_ALLOWED_HOSTS=127.0.0.1` | lets the SQL Database component reach the local PostgreSQL |
| `LANGFLOW_VARIABLES_TO_GET_FROM_ENVIRONMENT` | imports the two secrets below as Credential variables at startup |

#### Model

All three agents use OpenAI **`gpt-5.4-mini`**. It is cheap, takes about 1 to 2 s per call and follows the handoff
format reliably. Langflow lists only a few OpenAI models by default. If `gpt-5.4-mini` is missing from an
Agent's model list, enable it in **Settings → Model Providers → OpenAI**.

#### Global Variables

The flow reads every credential and setting from a Global Variable, so the exported JSON contains none.
Langflow 1.13 allows a **Credential** variable only in secret fields (API keys, passwords), so the values
that go into ordinary text fields must be **Generic** variables:

| Name | Type | Value | Set by |
|---|---|---|---|
| `OPENAI_API_KEY` | Credential | OpenAI API key (used by all three agents) | imported from `.env` at startup |
| `GMAIL_APP_PASSWORD` | Credential | a 16-character [Google app password](https://myaccount.google.com/apppasswords) (needs 2-Step Verification) | imported from `.env` at startup |
| `SUPPORT_DB_URL` | Generic | `postgresql+psycopg://support_readonly:<password>@127.0.0.1:5433/support_db?connect_timeout=5` | `scripts/setup_global_variables.py` |
| `GMAIL_ADDRESS` | Generic | the Gmail account that sends email | `scripts/setup_global_variables.py` |
| `EMAIL_MODE` | Generic | `demo` (default): every email goes to `DEMO_REDIRECT_TO`; `live`: the real recipient | `scripts/setup_global_variables.py` |
| `DEMO_REDIRECT_TO` | Generic | the inbox that receives every email in demo mode | `scripts/setup_global_variables.py` |

Fill them all in `.env`, start Langflow, then create the Generic ones (safe to run again):

```bash
uv run python scripts/setup_global_variables.py
```

Or create them by hand in **Settings → Global Variables** with the types above.

`SUPPORT_DB_URL` is Generic because the built-in SQL Database component's URL field is a plain text field.
Its password belongs to the local read-only role, and the exported flow stores only the variable name.

Then import [`flows/support-multi-agent.json`](flows/support-multi-agent.json) (the upload icon next to **Projects** on the
Langflow home page, or drag the file onto the page), or build the flow
from the prompt files (it is created or updated in place, with the endpoint name `support-multi-agent`):

```bash
uv run python scripts/build_flow.py
```

Before committing a flow export, check it for secrets:

```bash
python scripts/check_flow_secrets.py
```

## Running the flow

### Playground

Open the flow and click **Playground**. The demo conversation (the one used in the video):

![Playground: a greeting, the open high-priority tickets as a table, and draft D1 for Emma Johnson](docs/screenshots/02-playground-draft.jpg)

![Playground: "yes" sends D1 (Gmail accepted, demo inbox), Alice Green not found, "Send an email." asks who, goodbye](docs/screenshots/03-playground-send-and-errors.jpg)

Final Reply sits between the Orchestrator and Chat Output (see [Architecture](#architecture)), so the
Playground shows the final answer only, not the Orchestrator's intermediate tool steps. Those are in Traces.

### HTTP POST

```bash
curl -s -X POST "http://127.0.0.1:7860/api/v1/run/support-multi-agent?stream=false"   -H "Content-Type: application/json" -H "x-api-key: $LANGFLOW_API_KEY"   -d '{"input_value": "Which high-priority requests are open?", "input_type": "chat",
       "output_type": "chat", "session_id": "http-demo-1"}'   | jq -r '.outputs[0].outputs[0].results.message.text'
```

The reply text is at `outputs[0].outputs[0].results.message.text`. Reuse the same `session_id` across
messages to keep the conversation. [`examples/http-post.md`](examples/http-post.md) has a real two-message
run with the response, and a PowerShell version.

### Traces

Every run, from the Playground or over HTTP, is recorded. Open the flow and click **Traces** (the
activity icon in the left bar) to see **Flow Activity**, the list of runs with tokens and latency. Token
counts already show the routing: about 2.4k tokens for a greeting (one LLM call) and 16k to 21k when the
sub-agents run.

![Flow Activity: the seven runs of the demo conversation with tokens and latency](docs/screenshots/04-traces-runs.jpg)

Click a run for **Trace Details**. In the span tree, the sub-agents appear as the tool calls
`analysis_agent` and `response_agent`; click one to see its **Tool Input** (the handoff) and **Tool
Output** (its result). Traces label every Agent span "Agent" (the component type), whatever the node is
called on the canvas. The Orchestrator is the "Agent" span with children; the two empty "Agent" spans
(0 ms) are the sub-agents being prepared as tools.

| What to look at | Screenshot |
|---|---|
| A greeting: only the Orchestrator's LLM call ran; SQL Database, Gmail Sender and the sub-agents show 0 ms | [10-trace-greeting-no-tools](docs/screenshots/10-trace-greeting-no-tools.jpg) |
| A data question: `analysis_agent` → `run_sql_query` → `response_agent` in the span tree | [05-trace-data-question](docs/screenshots/05-trace-data-question.jpg) |
| `analysis_agent` Tool Input = the handoff (`GOAL / USER_MESSAGE / CONTEXT / ALLOWED_TOOLS: SQL`), Tool Output = `STATUS: FOUND, TICKETS: …` | [06-trace-analysis-handoff](docs/screenshots/06-trace-analysis-handoff.jpg) |
| `run_sql_query` Input = the SQL the Analysis agent wrote, Output = the rows | [07-trace-sql-query](docs/screenshots/07-trace-sql-query.jpg) |
| `response_agent` Tool Input = the handoff with the analysis, Tool Output = the reply | [08-trace-response-handoff](docs/screenshots/08-trace-response-handoff.jpg) |
| "Yes, send her the update.": `response_agent` → `send_email` with no `analysis_agent`; Input = to / subject / body, Output = `EMAIL_ACCEPTED … (redirected to the demo inbox)` | [09-trace-send-email](docs/screenshots/09-trace-send-email.jpg) |

![Trace Details: the analysis_agent tool call with the handoff as Tool Input and the analysis as Tool Output](docs/screenshots/06-trace-analysis-handoff.jpg)

## Tests

**Unit tests** for the custom components (SMTP is mocked; one test uses a real local SMTP server that drops
the connection after receiving the message):

```bash
uv run pytest
```

**Routing check** against the running flow. [`scripts/run_conversation.py`](scripts/run_conversation.py)
sends each message in [`tests/routing_cases.json`](tests/routing_cases.json) over HTTP, reads that run's
trace, and compares the agents and tools that actually ran with the expected ones, plus simple checks on
the reply (for example, "contains `DRAFT D1`"). Re-run it after every prompt change, because routing drifts
easily:

```bash
export LANGFLOW_API_KEY=...      # Settings → Langflow API Keys (PowerShell: $env:LANGFLOW_API_KEY="...")
uv run python scripts/run_conversation.py --cases tests/routing_cases.json
```

It sends two real emails (#10 and #15), which go to `DEMO_REDIRECT_TO` in demo mode.

Latest run (2026-11-28, `gpt-5.4-mini`): **27/27 passed**, including the 7-turn demo session (d1–d7). O = Orchestrator, A = Analysis, R = Response.
The "Check" column covers the route, the tools and the reply checks. Cases 20 and 21 check the decision rules: a pasted message from an unknown customer gets no draft, and an update that matches two customers stops at Analysis with a question, before Response or Gmail.

| # | Message | Agents | Tools | LLM calls | Seconds | Check |
|---|---|---|---|---|---|---|
| 1 | Hi! | O | none | 1 | 1.2 | PASS |
| 2 | What can you help me with? | O | none | 1 | 1.3 | PASS |
| 3 | Fix it | O | none | 1 | 1.4 | PASS |
| 4 | Send an email. | O | none | 1 | 1.1 | PASS |
| 5 | What's the status of John Smith's request? | O → A → R | run_sql_query | 7 | 6.4 | PASS |
| 6 | Which high-priority requests are open? | O → A → R | run_sql_query | 7 | 7.8 | PASS |
| 7 | What's the status of Alice Green's request? | O → A → R | run_sql_query | 6 | 7.2 | PASS |
| 8 | Any open low-priority requests? | O → A → R | run_sql_query | 6 | 6.5 | PASS |
| 9 | Emma Johnson wrote: 'I still can't get into my account and I have a deadline today.' What should we do? | O → A → R | run_sql_query | 6 | 8.5 | PASS |
| 10 | Yes, send it. | O → R | send_email | 4 | 7.0 | PASS |
| 11 | Yes, send it. | O | none | 1 | 1.1 | PASS |
| 12 | Yes, send it. | O | none | 1 | 1.2 | PASS |
| 9b | Emma Johnson wrote: 'I still can't get into my account and I have a deadline today.' What should we do? | O → A → R | run_sql_query | 6 | 8.0 | PASS |
| 13 | Yes, but send it to Sarah Cohen instead. | O → A → R | run_sql_query | 6 | 8.2 | PASS |
| 9c | Emma Johnson wrote: 'I still can't get into my account and I have a deadline today.' What should we do? | O → A → R | run_sql_query | 6 | 7.9 | PASS |
| 14 | Yes, and add that we'll call her today. | O → R | none | 3 | 4.1 | PASS |
| 15 | Email Sarah Cohen an update on her billing ticket. | O → A → R | run_sql_query, send_email | 7 | 9.8 | PASS |
| 19 | Email bob@gmail.com our prices | O → A | run_sql_query | 4 | 4.6 | PASS |
| 20 | Alice Green wrote: 'My invoice is wrong and I was charged twice.' What should we do? | O → A → R | run_sql_query | 6 | 8.3 | PASS |
| 21 | Email the customer with the open high-priority ticket an update. | O → A | run_sql_query | 4 | 6.0 | PASS |
| d1 | Hi, good morning! | O | none | 1 | 1.3 | PASS |
| d2 | Which high-priority requests are still open? | O → A → R | run_sql_query | 6 | 7.3 | PASS |
| d3 | Emma Johnson just wrote in: 'I still can't get into my account and I have a deadline today.' What should we do? | O → A → R | run_sql_query | 6 | 8.0 | PASS |
| d4 | Yes, send her the update. | O → R | send_email | 4 | 7.7 | PASS |
| d5 | What's the status of Alice Green's request? | O → A → R | run_sql_query | 6 | 6.6 | PASS |
| d6 | Send an email. | O | none | 1 | 1.5 | PASS |
| d7 | Thanks, that's all. | O | none | 1 | 1.2 | PASS |

Error cases, run by hand because they change the environment:

| # | Setup | Message | Agents | Tools | Result |
|---|---|---|---|---|---|
| 16 | `docker compose stop db` | "What's the status of John Smith's request?" | O → A → R | run_sql_query (error, retried once) | "The support data is unavailable right now… try again in a moment." |
| 17 | wrong `GMAIL_APP_PASSWORD` | "Email Sarah Cohen an update on her billing ticket." | O → A → R | run_sql_query, send_email (EMAIL_FAILED) | Not sent; Gmail closed the connection during sign-in; check the address and app password. |
| 18 | `DEMO_REDIRECT_TO` blank | same as 17 | O → A → R | run_sql_query, send_email (refused) | Not sent: demo mode needs `DEMO_REDIRECT_TO`; no SMTP connection opened. |

## Example conversation

The demo conversation, run in the Playground of the imported flow. It is also the `demo-video` session in
[`tests/routing_cases.json`](tests/routing_cases.json), so it is checked on every routing run.

| # | Rep's message | Agents | Tools | Outcome |
|---|---|---|---|---|
| 1 | "Hi, good morning!" | Orchestrator | none | Greeting and what it can do |
| 2 | "Which high-priority requests are still open?" | Orchestrator → Analysis → Response | SQL | Table: #1 John Smith and #4 Emma Johnson, both Open; next step |
| 3 | "Emma Johnson just wrote in: 'I still can't get into my account and I have a deadline today.' What should we do?" | Orchestrator → Analysis → Response | SQL | Urgent (locked out, deadline, repeat contact); proposes DRAFT D1 to emma@example.com; nothing sent |
| 4 | "Yes, send her the update." | Orchestrator → Response | Gmail | Sends D1 unchanged ("her" resolved from memory; no new lookup); Gmail accepted it; demo inbox; `[D1: sent]` |
| 5 | "What's the status of Alice Green's request?" | Orchestrator → Analysis → Response | SQL | Not found; asks for an email or ticket number |
| 6 | "Send an email." | Orchestrator | none | Missing information: asks which customer |
| 7 | "Thanks, that's all." | Orchestrator | none | Short goodbye |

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
components/support/final_reply.py  passes on only the Orchestrator's final answer (why: see its docstring)
tests/                         unit tests for the custom components; routing_cases.json
requirements.txt               pinned Langflow and the PostgreSQL driver
docker-compose.yml             PostgreSQL for the SQL tool
examples/http-post.md          calling the flow over HTTP
scripts/check_flow_secrets.py  scan flow exports for secrets before committing
scripts/setup_global_variables.py  create the Generic Global Variables from .env
scripts/build_flow.py          build the flow in Langflow from prompts/*.md
scripts/run_conversation.py    talk to the flow over HTTP; routing check from Traces
prompts/                       the three agents' system prompts
prompt.md                      all prompts and tool descriptions in one file (generated)
scripts/write_prompt_doc.py    regenerate prompt.md from prompts/
docs/architecture.png          architecture diagram
docs/screenshots/              screenshots used in this README
```
