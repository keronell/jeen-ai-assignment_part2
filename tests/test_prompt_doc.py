import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from write_prompt_doc import OUT, render  # noqa: E402


def test_prompt_md_is_up_to_date():
    assert OUT.read_text(encoding="utf-8") == render(), (
        "prompt.md is out of date: run `uv run python scripts/write_prompt_doc.py`"
    )
