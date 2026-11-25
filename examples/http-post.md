# Running the flow with HTTP POST

Langflow exposes every flow at `POST /api/v1/run/<flow-id>`. Find the flow ID and a ready-made
snippet in Langflow under the flow's **API access** panel. Create a Langflow API key in the settings
and keep it in an environment variable, not in this file.

Use the same `session_id` for every message of one conversation so the flow keeps its chat history.

**bash**

```bash
curl -X POST "http://localhost:7860/api/v1/run/$FLOW_ID" \
  -H "Content-Type: application/json" \
  -H "x-api-key: $LANGFLOW_API_KEY" \
  -d '{
        "input_value": "What is the status of the request from John Smith?",
        "input_type": "chat",
        "output_type": "chat",
        "session_id": "demo-1"
      }'
```

**PowerShell**

```powershell
$body = @{
  input_value = "What is the status of the request from John Smith?"
  input_type  = "chat"
  output_type = "chat"
  session_id  = "demo-1"
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://localhost:7860/api/v1/run/$env:FLOW_ID" `
  -Headers @{ "x-api-key" = $env:LANGFLOW_API_KEY } -ContentType "application/json" -Body $body
```

## Real run

_TODO: paste a real request and the response from the finished flow._
