# Running the flow with HTTP POST

Langflow runs a flow at `POST /api/v1/run/<flow-id or endpoint name>`. This flow's endpoint name is
**`support-multi-agent`**, so the URL doesn't depend on the flow id. The flow's **API access** panel in
Langflow shows ready-made snippets as well.

- Authentication: a Langflow API key (**Settings → Langflow API Keys**) in the `x-api-key` header. Keep
  it in an environment variable, not in a file or on screen.
- `?stream=false` returns one JSON response.
- Use the same `session_id` for every message of one conversation, so the Orchestrator sees the chat
  history (earlier findings, pending email drafts).
- The reply text is at **`outputs[0].outputs[0].results.message.text`**.

## bash

```bash
export LANGFLOW_API_KEY=...   # your key

curl -s -X POST "http://127.0.0.1:7860/api/v1/run/support-multi-agent?stream=false" \
  -H "Content-Type: application/json" \
  -H "x-api-key: $LANGFLOW_API_KEY" \
  -d '{
        "input_value": "What'\''s the status of John Smith'\''s request?",
        "input_type": "chat",
        "output_type": "chat",
        "session_id": "http-demo-1"
      }' \
  | jq -r '.outputs[0].outputs[0].results.message.text'
```

## PowerShell

```powershell
$env:LANGFLOW_API_KEY = "..."   # your key

$body = @{
  input_value = "What's the status of John Smith's request?"
  input_type  = "chat"
  output_type = "chat"
  session_id  = "http-demo-1"
} | ConvertTo-Json

$r = Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:7860/api/v1/run/support-multi-agent?stream=false" `
  -Headers @{ "x-api-key" = $env:LANGFLOW_API_KEY } -ContentType "application/json" -Body $body
$r.outputs[0].outputs[0].results.message.text
```

## Real run

Two messages in one session, sent to the flow imported from
[`flows/support-multi-agent.json`](../flows/support-multi-agent.json) into a fresh Langflow 1.13.4
(2026-11-27). The second message only works because the session keeps the conversation: "And Emma
Johnson's?" means "what's the status of Emma Johnson's request?".

Request 1: `"input_value": "What's the status of John Smith's request?", "session_id": "http-demo-1"`

Response (trimmed; the full response also carries timestamps, ids, token usage and logs):

```json
{
  "session_id": "http-demo-1",
  "outputs": [
    {
      "outputs": [
        {
          "component_display_name": "Chat Output",
          "results": {
            "message": {
              "text": "John Smith's request (#1, Login Issue) is **Open** with **High** priority, and it was opened on 2026-11-25. **Next step:** assign it to an agent today, since it's a high-priority login issue.",
              "sender": "Machine",
              "sender_name": "AI",
              "session_id": "http-demo-1"
            }
          }
        }
      ]
    }
  ]
}
```

Request 2: `"input_value": "And Emma Johnson's?", "session_id": "http-demo-1"` →

```text
Emma Johnson's request (#4, Account Access) is **Open** with **High** priority. It was opened on
2026-11-25. **Next step:** assign it to an agent today, since account access issues are high priority.
```

Each HTTP run appears in **Traces** like a Playground run, with the same agent and tool spans.

## Routing check over HTTP

[`scripts/run_conversation.py`](../scripts/run_conversation.py) sends messages the same way and then
reads each run's trace to show which agents and tools ran:

```bash
uv run python scripts/run_conversation.py "Hi!" "Which high-priority requests are open?"
```
