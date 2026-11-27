"""Send messages to the flow over HTTP and show which agents and tools ran, from Langflow Traces.

Two uses:

  1. Talk to the flow (one session):
       uv run python scripts/run_conversation.py "Hi!" "Which high-priority requests are open?"

  2. Routing check: run the cases in tests/routing_cases.json and compare the agents and tools
     that actually ran (read from the trace of each run) with the expected ones, plus simple
     contains / not_contains checks on the reply:
       uv run python scripts/run_conversation.py --cases tests/routing_cases.json [--only 9,10]

The HTTP call uses a Langflow API key from the LANGFLOW_API_KEY environment variable (create one in
Settings → Langflow API Keys). Reading Traces signs in with LANGFLOW_SUPERUSER / _PASSWORD from .env.
Agents: O = Orchestrator, A = Analysis (seen as the analysis_agent tool call), R = Response
(response_agent tool call).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from setup_global_variables import Langflow, read_env  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
ENDPOINT = "support-multi-agent"
AGENT_TOOLS = {"analysis_agent": "A", "response_agent": "R"}


def run_flow(base_url: str, api_key: str, message: str, session_id: str) -> tuple[str, float]:
    body = {"input_value": message, "input_type": "chat", "output_type": "chat", "session_id": session_id}
    req = urllib.request.Request(
        f"{base_url}/api/v1/run/{ENDPOINT}?stream=false",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-api-key": api_key},
        method="POST",
    )
    start = time.time()
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}: {e.read().decode(errors='replace')[:500]}", time.time() - start
    # The reply text of a chat flow: outputs[0].outputs[0].results.message.text
    return data["outputs"][0]["outputs"][0]["results"]["message"]["text"], time.time() - start


def trace_ids(lf: Langflow, flow_id: str, session_id: str) -> set[str]:
    traces = lf.request("GET", f"/monitor/traces?flow_id={flow_id}&session_id={session_id}&size=50")
    return {t["id"] for t in traces.get("traces", [])}


def trace_summary(lf: Langflow, flow_id: str, session_id: str, before: set[str]) -> tuple[str, list[str], int]:
    """Return (agents path, tools in call order, LLM call count) for the session's new trace."""
    new = []
    for _ in range(30):  # traces are written just after the run returns
        traces = lf.request("GET", f"/monitor/traces?flow_id={flow_id}&session_id={session_id}&size=50")
        new = [t for t in traces.get("traces", []) if t["id"] not in before]
        if new:
            break
        time.sleep(0.5)
    if not new:
        return "?", [], 0
    detail = lf.request("GET", f"/monitor/traces/{new[0]['id']}")

    # Sub-agent spans appear twice in the tree: under the tool call, and again as copies with their
    # own start times but the same latency and token counts. Count each call once by those.
    tools: dict[tuple, tuple] = {}
    llm: set[tuple] = set()

    def walk(span):
        usage = span.get("tokenUsage") or {}
        key = (span.get("name"), span.get("latencyMs"), usage.get("totalTokens"))
        if span.get("type") == "tool":
            tools.setdefault(key, (span.get("startTime") or "", span.get("name")))
        elif span.get("type") == "llm":
            llm.add(key)
        for child in span.get("children", []):
            walk(child)

    for span in detail.get("spans", []):
        walk(span)
    ordered = [name for _start, name in sorted(tools.values())]
    path = "O" + "".join(f">{AGENT_TOOLS[t]}" for t in ordered if t in AGENT_TOOLS)
    other = list(dict.fromkeys(t for t in ordered if t not in AGENT_TOOLS))
    return path, other, len(llm)


def matches(expected: str, actual: str) -> bool:
    """expected is one option or several separated by "|", e.g. "O|O>A>R" or "none|run_sql_query"."""
    return actual in expected.split("|")


def tool_key(tools: list[str]) -> str:
    return ",".join(sorted(set(tools))) or "none"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("messages", nargs="*")
    parser.add_argument("--cases", type=Path)
    parser.add_argument("--only", help="comma-separated case ids to run (their whole sessions run)")
    parser.add_argument("--session", default=None)
    parser.add_argument("--url", default="http://127.0.0.1:7860")
    parser.add_argument("--env-file", default=REPO / ".env", type=Path)
    parser.add_argument("--report", type=Path, help="write a Markdown table of the results here")
    args = parser.parse_args()

    api_key = os.environ.get("LANGFLOW_API_KEY", "")
    if not api_key:
        raise SystemExit("Set LANGFLOW_API_KEY (Settings → Langflow API Keys) in your shell.")
    env = read_env(args.env_file)
    lf = Langflow(args.url)
    lf.login(env.get("LANGFLOW_SUPERUSER", ""), env.get("LANGFLOW_SUPERUSER_PASSWORD", ""))
    flows = [f for f in lf.request("GET", "/flows/?get_all=true&header_flows=true") if f.get("endpoint_name") == ENDPOINT]
    if not flows:
        raise SystemExit(f"No flow with endpoint '{ENDPOINT}'. Run scripts/build_flow.py or import the flow.")
    flow_id = flows[0]["id"]

    if args.cases:
        sessions = json.loads(args.cases.read_text(encoding="utf-8"))
        if args.only:
            wanted = {s.strip() for s in args.only.split(",")}
            sessions = [s for s in sessions if any(str(t["id"]) in wanted for t in s["turns"])]
    else:
        sessions = [{"session": args.session or "chat", "turns": [{"id": i + 1, "message": m} for i, m in enumerate(args.messages)]}]

    rows, failures = [], 0
    run_tag = uuid.uuid4().hex[:6]
    for s in sessions:
        session_id = args.session or f"{s['session']}-{run_tag}"
        print(f"\n=== session {session_id}")
        for turn in s["turns"]:
            before = trace_ids(lf, flow_id, session_id)
            reply, seconds = run_flow(args.url, api_key, turn["message"], session_id)
            path, tools, n_llm = trace_summary(lf, flow_id, session_id, before)
            ok = None
            if "agents" in turn:
                missing = [c for c in turn.get("contains", []) if c.lower() not in reply.lower()]
                unwanted = [c for c in turn.get("not_contains", []) if c.lower() in reply.lower()]
                ok = (
                    matches(turn["agents"], path)
                    and matches(turn.get("tools", "none"), tool_key(tools))
                    and not missing
                    and not unwanted
                )
                failures += not ok
            mark = "" if ok is None else ("PASS" if ok else "FAIL")
            print(f"\n[{turn['id']}] {turn['message']}")
            print(f"    agents={path} tools={tools or '-'} llm_calls={n_llm} {seconds:.1f}s {mark}")
            if ok is False:
                print(f"    expected agents={turn['agents']} tools={turn.get('tools', 'none')}")
                if missing or unwanted:
                    print(f"    reply is missing {missing} / should not contain {unwanted}")
            print("    " + reply.replace("\n", "\n    "))
            rows.append((turn["id"], turn["message"], path, ", ".join(tools) or "none", n_llm, f"{seconds:.1f}", mark, reply))

    if args.report:
        lines = ["| # | Message | Agents | Tools | LLM calls | Seconds | Check |", "|---|---|---|---|---|---|---|"]
        for r in rows:
            lines.append(f"| {r[0]} | {r[1]} | {r[2].replace('>', ' → ')} | {r[3]} | {r[4]} | {r[5]} | {r[6]} |")
        args.report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if args.cases:
        print(f"\n{len(rows) - failures}/{len(rows)} routing checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
