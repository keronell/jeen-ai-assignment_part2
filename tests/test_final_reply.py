"""Tests for the Final Reply component's text extraction."""

import importlib.util
from pathlib import Path

from lfx.schema.content_types import TextContent, ToolContent
from lfx.schema.message import Message

_PATH = Path(__file__).resolve().parents[1] / "components" / "support" / "final_reply.py"
_spec = importlib.util.spec_from_file_location("final_reply", _PATH)
final_reply = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(final_reply)
final_text = final_reply.final_text


def tool(name):
    return ToolContent(name=name, tool_input={"input_value": "..."}, output="...")


def test_keeps_only_the_orchestrators_final_answer():
    # The shape Langflow 1.13 produces for an Orchestrator with agents as tools.
    message = Message(
        content_blocks=[
            tool("analysis_agent"),
            tool("run_sql_query"),
            TextContent(text="STATUS: FOUND\nRECORDS: id=1 | John Smith | ..."),  # Analysis output
            tool("response_agent"),
            TextContent(text="John Smith's request is open."),  # Response output
            TextContent(text="John Smith's request is open and High priority."),  # Orchestrator
        ]
    )
    assert final_text(message) == "John Smith's request is open and High priority."


def test_skips_trailing_empty_text_blocks():
    message = Message(content_blocks=[TextContent(text="The answer."), tool("x"), TextContent(text="  ")])
    assert final_text(message) == "The answer."


def test_plain_message_without_blocks_is_passed_through():
    assert final_text(Message(text="Hi! How can I help?")) == "Hi! How can I help?"


def test_string_and_none():
    assert final_text("  hello ") == "hello"
    assert final_text(None) == ""
