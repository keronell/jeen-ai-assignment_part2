"""Scan Langflow flow exports for secrets before committing them.

Usage:
    python scripts/check_flow_secrets.py [FILE.json ...]

Without arguments it scans flows/*.json. Exits 1 and lists the JSON path and the
kind of each suspicious value (never the value itself), or exits 0 if nothing
is found. Credentials belong in Langflow Global Variables: a field that uses a
global variable stores only the variable's name, with "load_from_db": true.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

# Known credential formats, and connection URLs with an inline password.
VALUE_PATTERNS = {
    "Google API key": re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),
    "Anthropic API key": re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "OpenAI or Langflow API key": re.compile(r"sk-(?!ant-)(?:proj-)?[A-Za-z0-9_\-]{20,}"),
    "Google OAuth access token": re.compile(r"ya29\.[0-9A-Za-z_\-]{20,}"),
    "Google OAuth client secret": re.compile(r"GOCSPX-[0-9A-Za-z_\-]{20,}"),
    "URL with an inline password": re.compile(r"[a-z][a-z0-9+.\-]*://[^/\s:@]+:[^@\s/]+@", re.IGNORECASE),
    "Private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}
# Fields with these names should hold nothing, or a global-variable name.
SECRET_FIELD = re.compile(r"api[_-]?key|password|secret|token|credential", re.IGNORECASE)


def scan(node, path: str = "$"):
    """Yield (json_path, reason) for every suspicious value in a parsed flow."""
    if isinstance(node, dict):
        # Langflow template field: {"name": "api_key", "value": "...", "load_from_db": false}
        name = str(node.get("name") or "")
        value = node.get("value")
        if (SECRET_FIELD.search(name) and isinstance(value, str) and value.strip()
                and not node.get("load_from_db")):
            yield f"{path}.value", f"field '{name}' holds a literal value; use a Global Variable"
        for key, child in node.items():
            yield from scan(child, f"{path}.{key}")
    elif isinstance(node, list):
        for i, child in enumerate(node):
            yield from scan(child, f"{path}[{i}]")
    elif isinstance(node, str):
        for label, pattern in VALUE_PATTERNS.items():
            if pattern.search(node):
                yield path, label


def main(argv: list[str]) -> int:
    """Scan the given files (default flows/*.json) and return the exit code."""
    files = [Path(a) for a in argv] or sorted(Path("flows").glob("*.json"))
    if not files:
        print("No flow exports found (flows/*.json).")
        return 0
    findings = 0
    for file in files:
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"{file}: could not read ({type(exc).__name__})")
            findings += 1
            continue
        for json_path, reason in scan(data):
            print(f"{file}: {json_path}: {reason}")
            findings += 1
    print("No secrets found." if not findings else f"{findings} finding(s). Fix them before committing.")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
