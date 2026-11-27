"""The setup script must read .env exactly as Langflow does (python-dotenv)."""

import importlib.util
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "setup_global_variables.py"
_spec = importlib.util.spec_from_file_location("setup_global_variables", _PATH)
setup_global_variables = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(setup_global_variables)


def test_reads_quotes_and_inline_comments_like_dotenv(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "# comment\n"
        "LANGFLOW_SUPERUSER_PASSWORD=\"strong-password'\"\n"
        "EMAIL_MODE=demo # local testing\n"
        "SUPPORT_DB_URL=postgresql+psycopg://u:p@127.0.0.1:5433/db?connect_timeout=5\n"
        "QUOTED_HASH='abc#def'\n"
        "EMPTY=\n",
        encoding="utf-8",
    )
    values = setup_global_variables.read_env(env)

    assert values["LANGFLOW_SUPERUSER_PASSWORD"] == "strong-password'"
    assert values["EMAIL_MODE"] == "demo"
    assert values["SUPPORT_DB_URL"] == "postgresql+psycopg://u:p@127.0.0.1:5433/db?connect_timeout=5"
    assert values["QUOTED_HASH"] == "abc#def"
    assert values["EMPTY"] == ""
