"""Export the "Support Multi-Agent" flow from a running Langflow to flows/support-multi-agent.json.

Uses Langflow's own download endpoint, the same one as the UI's Export with "Save with my API keys"
turned off: it clears secret field values and keeps only Global Variable names. The file is then
scanned with check_flow_secrets.py.

    uv run python scripts/export_flow.py [--env-file .env] [--url http://127.0.0.1:7860]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_flow_secrets import scan  # noqa: E402
from setup_global_variables import Langflow, read_env  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
ENDPOINT_NAME = "support-multi-agent"


def main() -> int:
    parser = argparse.ArgumentParser(description="Export the Support Multi-Agent flow to flows/.")
    parser.add_argument("--env-file", default=REPO / ".env", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:7860")
    parser.add_argument("--out", default=REPO / "flows" / f"{ENDPOINT_NAME}.json", type=Path)
    args = parser.parse_args()

    env = read_env(args.env_file)
    lf = Langflow(args.url)
    lf.login(env.get("LANGFLOW_SUPERUSER", ""), env.get("LANGFLOW_SUPERUSER_PASSWORD", ""))
    flows = [f for f in lf.request("GET", "/flows/?get_all=true&header_flows=true") if f.get("endpoint_name") == ENDPOINT_NAME]
    if not flows:
        raise SystemExit(f"No flow with endpoint '{ENDPOINT_NAME}' in {args.url}.")

    flow = lf.request("POST", "/flows/download/", [flows[0]["id"]])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(flow, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(f"Exported '{flow.get('name')}' to {args.out}")

    findings = list(scan(flow))
    for path, reason in findings:
        print(f"  SECRET? {path}: {reason}")
    if findings:
        print(f"{len(findings)} possible secret(s) found; do not commit this file.")
        return 1
    print("No secrets found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
