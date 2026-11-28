"""Build (or rebuild) the "Support Multi-Agent" flow in a running Langflow from prompts/*.md.

The exported JSON in flows/ is the deliverable; this script is how that flow is produced, so the
prompts in prompts/ stay the single source of truth and a rebuild is repeatable.

    Chat Input ─▶ Orchestrator ─▶ Final Reply ─▶ Chat Output
                     │ tools
          ┌──────────┴───────────┐
   Analysis Agent          Response Agent      (Agents in Tool Mode)
          │ tools                │ tools
     SQL Database           Gmail Sender

Usage, with Langflow running, the custom components loaded (LANGFLOW_COMPONENTS_PATH) and the
Global Variables set up (scripts/setup_global_variables.py):

    uv run python scripts/build_flow.py [--env-file .env] [--url http://127.0.0.1:7860]

It signs in with LANGFLOW_SUPERUSER / LANGFLOW_SUPERUSER_PASSWORD. If a flow with the same name exists
it is updated in place, so its id and endpoint stay the same.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from setup_global_variables import Langflow, read_env  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
FLOW_NAME = "Support Multi-Agent"
ENDPOINT_NAME = "support-multi-agent"
MODEL_PROVIDER = "OpenAI"
MODEL_NAME = "gpt-5.4-mini"

TOOLS = {
    "analysis": (
        "analysis_agent",
        "Looks up support requests in the database and returns a structured analysis (STATUS, TICKETS, "
        "CLASSIFICATION, URGENCY, MISSING_INFO, REQUIRED_ACTIONS). Use it for any question about customers "
        "or tickets, for a customer's message, and before emailing a customer. Never use it for greetings, "
        "general questions or unclear requests.",
    ),
    "response": (
        "response_agent",
        "Writes the final reply for the support rep from a handoff (TASK: answer, propose_draft, "
        "send_approved_draft or send_direct). Proposes email drafts; sends an email only for "
        "send_approved_draft or send_direct with ALLOWED_TOOLS: Gmail.",
    ),
    "sql": (
        "run_sql_query",
        "Runs one read-only SQL SELECT query on the support_requests table and returns the rows. "
        "Pass only the query.",
    ),
    "gmail": (
        "send_email",
        "Sends one email (to, subject, body) to a customer through Gmail. Returns EMAIL_ACCEPTED, "
        "EMAIL_FAILED or EMAIL_UNCERTAIN.",
    ),
}

NOTES = {
    "overview": (
        "# Support Multi-Agent\n\n"
        "An assistant for support reps. The **Orchestrator** decides what each message needs and calls the "
        "other two agents as tools, passing a written handoff (GOAL, USER_MESSAGE, CONTEXT, TASK, …).\n\n"
        "- Greeting or unclear request → Orchestrator answers alone, no tools.\n"
        "- Ticket question → Analysis (SQL) → Response.\n"
        "- \"Yes\" to a draft → Response (Gmail) only.\n\n"
        "**Final Reply** keeps only the Orchestrator's answer: Langflow would otherwise join the sub-agents' "
        "text into it. Every handoff is visible in **Traces** (Tool Input / Tool Output).",
        "neutral",
    ),
    "orchestrator": (
        "### Orchestrator\nRoutes each message, resolves references from the chat history, writes the "
        "handoffs, tracks email drafts (D1, D2, …) and relays the Response agent's text unchanged. "
        "Prompt: `prompts/orchestrator.md`.",
        "blue",
    ),
    "analysis": (
        "### Analysis Agent (tool: run_sql_query)\nQueries `support_requests` through a **read-only** "
        "database role, classifies the request, rates urgency and lists required actions. No chat history: "
        "it knows only its handoff. Prompt: `prompts/analysis.md`.",
        "amber",
    ),
    "response": (
        "### Response Agent (tool: send_email)\nWrites the reply for the rep, proposes email drafts and sends "
        "only an approved draft or an explicit send request. Reports EMAIL_ACCEPTED / FAILED / UNCERTAIN "
        "honestly. Prompt: `prompts/response.md`.",
        "lime",
    ),
}


class Builder:
    def __init__(self, lf: Langflow):
        self.lf = lf
        self.catalog = lf.request("GET", "/all")

    def template(self, category: str, key: str) -> dict:
        try:
            return copy.deepcopy(self.catalog[category][key])
        except KeyError:
            raise SystemExit(
                f"Component {category}/{key} not found. Is LANGFLOW_COMPONENTS_PATH=components set and "
                "Langflow restarted after adding components?"
            ) from None

    def custom(self, category: str, class_name: str) -> dict:
        key = next((k for k in self.catalog.get(category, {}) if class_name in k), None)
        if key is None:
            return self.template(category, class_name)
        return self.template(category, key)

    def tool_mode(self, node: dict, method: str, tool: tuple[str, str]) -> dict:
        """Switch a component to Tool Mode the way the UI toggle does, then name its action."""
        updated = self.lf.request(
            "POST",
            "/custom_component/update",
            {
                "code": node["template"]["code"]["value"],
                "template": node["template"],
                "field": "tool_mode",
                "field_value": True,
                "tool_mode": True,
            },
        )
        # The update returns a fresh template; keep the node's own name (e.g. "Analysis Agent").
        node = {**node, **updated, "tool_mode": True, "display_name": node["display_name"]}
        name, description = tool
        for action in node["template"]["tools_metadata"]["value"]:
            if action["display_name"] == method:
                # Keep the original tags: Langflow matches each tool to its action by tags[0].
                # Changing them silently drops the tool from the agent.
                action.update(
                    name=name, display_name=name, description=description, display_description=description, status=True
                )
            else:
                action["status"] = False  # e.g. the Agent's second action, json_response
        return node

    def model_option(self) -> list[dict]:
        def find():
            options = self.lf.request("GET", "/model_options/language")
            return next((o for o in options if o["name"] == MODEL_NAME and o["provider"] == MODEL_PROVIDER), None)

        option = find()
        if option is None:
            self.lf.request(
                "POST",
                "/models/enabled_models",
                [{"provider": MODEL_PROVIDER, "model_id": MODEL_NAME, "enabled": True, "model_type": "llm"}],
            )
            option = find()
        if option is None:
            raise SystemExit(f"{MODEL_PROVIDER} {MODEL_NAME} is not available. Is OPENAI_API_KEY set in Langflow?")
        return [option]

    def agent(self, display_name: str, prompt_file: str, *, history: int, max_iterations: int, stream: bool) -> dict:
        node = self.template("models_and_agents", "Agent")
        node["display_name"] = display_name
        values = {
            "model": self.model_option(),
            "system_prompt": (REPO / "prompts" / prompt_file).read_text(encoding="utf-8").strip(),
            "add_calculator_tool": False,
            "add_current_date_tool": False,
            "max_iterations": max_iterations,
            "n_messages": history,
            "stream": stream,
        }
        for key, value in values.items():
            node["template"][key]["value"] = value
        return node


def _esc(handle: dict) -> str:
    return json.dumps(handle).replace('"', "œ")


def edge(source: str, source_type: str, output: str, output_types: list[str], target: str, target_node: dict, field: str) -> dict:
    f = target_node["template"][field]
    sh = {"dataType": source_type, "id": source, "name": output, "output_types": output_types}
    th = {"fieldName": field, "id": target, "inputTypes": f.get("input_types"), "type": f.get("type")}
    return {
        "id": f"xy-edge__{source}{_esc(sh)}-{target}{_esc(th)}",
        "source": source,
        "target": target,
        "sourceHandle": _esc(sh),
        "targetHandle": _esc(th),
        "data": {"sourceHandle": sh, "targetHandle": th},
        "animated": False,
        "className": "",
        "selected": False,
    }


def node(node_id: str, type_name: str, data: dict, x: float, y: float) -> dict:
    return {
        "id": node_id,
        "type": "genericNode",
        "position": {"x": x, "y": y},
        "data": {"id": node_id, "type": type_name, "node": data, "showNode": True},
        "selected": False,
        "dragging": False,
    }


def note(note_id: str, text: str, color: str, x: float, y: float, width: int = 420, height: int = 260) -> dict:
    return {
        "id": note_id,
        "type": "noteNode",
        "position": {"x": x, "y": y},
        "width": width,
        "height": height,
        "measured": {"width": width, "height": height},
        "data": {
            "id": note_id,
            "type": "note",
            "node": {"description": text, "display_name": "", "documentation": "", "template": {"backgroundColor": color}},
        },
        "selected": False,
        "dragging": False,
        "resizing": False,
    }


def build(b: Builder) -> dict:
    chat_in = b.template("input_output", "ChatInput")
    chat_out = b.template("input_output", "ChatOutput")
    final = b.custom("support", "FinalReplyComponent")

    # The Orchestrator keeps the chat history (drafts, earlier findings). The sub-agents get none:
    # everything they know is in the handoff, which Traces show as the tool input.
    orch = b.agent("Orchestrator", "orchestrator.md", history=40, max_iterations=8, stream=True)
    analysis = b.tool_mode(
        b.agent("Analysis Agent", "analysis.md", history=0, max_iterations=6, stream=False),
        "message_response",
        TOOLS["analysis"],
    )
    response = b.tool_mode(
        b.agent("Response Agent", "response.md", history=0, max_iterations=4, stream=False),
        "message_response",
        TOOLS["response"],
    )

    sql = b.template("data_source", "SQLComponent")
    sql["template"]["database_url"].update(value="SUPPORT_DB_URL", load_from_db=True)
    sql = b.tool_mode(sql, "run_sql_query", TOOLS["sql"])

    gmail = b.tool_mode(b.custom("email", "GmailSenderComponent"), "send_email", TOOLS["gmail"])

    # Landscape layout: the main path in the top row, the agents and their tools below.
    nodes = [
        node("ChatInput", "ChatInput", chat_in, 0, 330),
        node("Orchestrator", "Agent", orch, 480, 260),
        node("FinalReply", "FinalReply", final, 960, 330),
        node("ChatOutput", "ChatOutput", chat_out, 1380, 330),
        node("SQLDatabase", "SQLComponent", sql, -300, 760),
        node("AnalysisAgent", "Agent", analysis, 180, 720),
        node("ResponseAgent", "Agent", response, 840, 720),
        node("GmailSender", "GmailSender", gmail, 1320, 760),
        note("note-overview", *NOTES["overview"], -660, 120, width=540, height=600),
        note("note-orchestrator", *NOTES["orchestrator"], 480, 0, height=200),
        note("note-analysis", *NOTES["analysis"], -780, 760, height=240),
        note("note-response", *NOTES["response"], 1800, 760, height=240),
    ]
    by_id = {n["id"]: n["data"]["node"] for n in nodes if n["type"] == "genericNode"}
    edges = [
        edge("ChatInput", "ChatInput", "message", ["Message"], "Orchestrator", by_id["Orchestrator"], "input_value"),
        edge("Orchestrator", "Agent", "response", ["Message"], "FinalReply", by_id["FinalReply"], "agent_message"),
        edge("FinalReply", "FinalReply", "final_reply", ["Message"], "ChatOutput", by_id["ChatOutput"], "input_value"),
        edge("AnalysisAgent", "Agent", "component_as_tool", ["Tool"], "Orchestrator", by_id["Orchestrator"], "tools"),
        edge("ResponseAgent", "Agent", "component_as_tool", ["Tool"], "Orchestrator", by_id["Orchestrator"], "tools"),
        edge("SQLDatabase", "SQLComponent", "component_as_tool", ["Tool"], "AnalysisAgent", by_id["AnalysisAgent"], "tools"),
        edge("GmailSender", "GmailSender", "component_as_tool", ["Tool"], "ResponseAgent", by_id["ResponseAgent"], "tools"),
    ]
    return {
        "name": FLOW_NAME,
        "description": "Three agents (Orchestrator, Analysis, Response) with SQL and Gmail tools for a support team.",
        "endpoint_name": ENDPOINT_NAME,
        "data": {"nodes": nodes, "edges": edges, "viewport": {"x": 560, "y": 40, "zoom": 0.5}},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Support Multi-Agent flow in Langflow.")
    parser.add_argument("--env-file", default=REPO / ".env", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:7860")
    args = parser.parse_args()

    env = read_env(args.env_file)
    lf = Langflow(args.url)
    lf.login(env.get("LANGFLOW_SUPERUSER", ""), env.get("LANGFLOW_SUPERUSER_PASSWORD", ""))

    flow = build(Builder(lf))
    existing = [f for f in lf.request("GET", "/flows/?get_all=true&header_flows=true") if f.get("name") == FLOW_NAME]
    if existing:
        flow_id = existing[0]["id"]
        lf.request("PATCH", f"/flows/{flow_id}", flow)
        print(f"Updated flow '{FLOW_NAME}' ({flow_id})")
    else:
        flow_id = lf.request("POST", "/flows/", flow)["id"]
        print(f"Created flow '{FLOW_NAME}' ({flow_id})")
    print(f"Run it over HTTP: POST {args.url}/api/v1/run/{ENDPOINT_NAME}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
