"""Create or update the flow's Generic Global Variables in a running Langflow from .env.

Why this exists: Langflow imports LANGFLOW_VARIABLES_TO_GET_FROM_ENVIRONMENT as *Credential*
variables, and since 1.13 a Credential variable may only fill a secret field (API key, password).
These four values go into ordinary text fields (the SQL Database URL and the Gmail Sender's
address, mode and redirect), so they must be *Generic* variables:

    SUPPORT_DB_URL  GMAIL_ADDRESS  EMAIL_MODE  DEMO_REDIRECT_TO

The secrets (GOOGLE_API_KEY, GMAIL_APP_PASSWORD) stay Credential variables imported from .env.

Usage, with Langflow running (in the Python environment that has Langflow):
    uv run python scripts/setup_global_variables.py [--env-file .env] [--url http://127.0.0.1:7860]

It reads the env file with python-dotenv, like `langflow run --env-file`, signs in with
LANGFLOW_SUPERUSER / LANGFLOW_SUPERUSER_PASSWORD and is safe to run again. Values are never printed.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

GENERIC_VARIABLES = ("SUPPORT_DB_URL", "GMAIL_ADDRESS", "EMAIL_MODE", "DEMO_REDIRECT_TO")
OPTIONAL = {"DEMO_REDIRECT_TO"}  # only required in demo mode


def read_env(path: Path) -> dict[str, str]:
    """Read the env file with python-dotenv, the parser `langflow run --env-file` uses.

    Same quoting, escapes and inline-comment rules, so the script signs in and stores exactly the
    values Langflow loads.
    """
    try:
        from dotenv import dotenv_values
    except ImportError:
        raise SystemExit(
            "python-dotenv is missing. Run this with the Python environment that has Langflow:\n"
            "  uv run python scripts/setup_global_variables.py"
        ) from None
    return {key: value or "" for key, value in dotenv_values(path, encoding="utf-8").items()}


class Langflow:
    def __init__(self, base_url: str):
        self.base = base_url.rstrip("/") + "/api/v1"
        self.token = ""

    def request(self, method: str, path: str, body=None, form=None):
        headers = {"Accept": "application/json"}
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            raise SystemExit(f"{method} {path} failed: HTTP {e.code} {detail}") from None
        except urllib.error.URLError as e:
            raise SystemExit(f"Cannot reach Langflow at {self.base}: {e.reason}. Is it running?") from None
        return json.loads(raw) if raw else None

    def login(self, username: str, password: str) -> None:
        if not username or not password:
            raise SystemExit("Set LANGFLOW_SUPERUSER and LANGFLOW_SUPERUSER_PASSWORD in the env file.")
        self.token = self.request("POST", "/login", form={"username": username, "password": password})["access_token"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--env-file", default=".env", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:7860")
    args = parser.parse_args()

    if not args.env_file.exists():
        raise SystemExit(f"{args.env_file} not found (copy .env.example to .env and fill it in).")
    env = read_env(args.env_file)

    lf = Langflow(args.url)
    lf.login(env.get("LANGFLOW_SUPERUSER", ""), env.get("LANGFLOW_SUPERUSER_PASSWORD", ""))
    existing = {v["name"]: v for v in lf.request("GET", "/variables/")}

    missing = []
    for name in GENERIC_VARIABLES:
        value = env.get(name, "")
        if not value:
            if name not in OPTIONAL:
                missing.append(name)
            print(f"  skip     {name} (empty in {args.env_file})")
            continue
        current = existing.get(name)
        if current and current.get("type") != "Generic":
            # A Credential variable can't be used in these text fields; replace it.
            lf.request("DELETE", f"/variables/{current['id']}")
            current = None
            action = "replaced (was Credential)"
        else:
            action = "updated" if current else "created"
        if current:
            lf.request("PATCH", f"/variables/{current['id']}", {"id": current["id"], "name": name, "value": value})
        else:
            lf.request("POST", "/variables/", {"name": name, "value": value, "type": "Generic", "default_fields": []})
        print(f"  {action:8} {name} (Generic)")

    if missing:
        print(f"Missing in {args.env_file}: {', '.join(missing)}", file=sys.stderr)
        return 1
    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
