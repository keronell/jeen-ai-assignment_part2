"""Final Reply: keeps only the Orchestrator's final answer for the chat.

Why this exists: in Langflow 1.13 an Agent builds its message from every model round it sees,
and when other agents run as its tools, their model rounds bubble up into the same event stream.
The Orchestrator's ``Message.text`` therefore joins the Analysis output, the Response output and
the Orchestrator's own final answer into one text. That text would be shown to the user, returned
over HTTP and stored in the session memory the Orchestrator reads on the next turn.

This component sits between the Orchestrator and Chat Output and passes on only the last text
block, which is the Orchestrator's final answer (each round is appended in order). The full
exchange between the agents stays visible in Langflow Traces.
"""

from __future__ import annotations

from lfx.custom.custom_component.component import Component
from lfx.io import MessageInput, Output
from lfx.schema.content_types import TextContent
from lfx.schema.message import Message


def final_text(message: Message | str | None) -> str:
    """Return the last non-empty text block of a message, or its plain text if it has none."""
    if message is None:
        return ""
    if isinstance(message, str):
        return message.strip()
    for block in reversed(message.content_blocks or []):
        if isinstance(block, TextContent) and block.text and block.text.strip():
            return block.text.strip()
    data_text = (message.data or {}).get(message.text_key) if hasattr(message, "text_key") else None
    if isinstance(data_text, str) and data_text.strip():
        return data_text.strip()
    return (message.text or "").strip()


class FinalReplyComponent(Component):
    display_name = "Final Reply"
    description = (
        "Passes on only the Orchestrator's final answer. Langflow joins the text of agents used as "
        "tools into the parent agent's message; the full exchange stays visible in Traces."
    )
    documentation = "https://github.com/keronell/jeen-ai-assignment_part2"
    icon = "message-square-text"
    name = "FinalReply"

    inputs = [
        MessageInput(
            name="agent_message",
            display_name="Agent Message",
            info="The Orchestrator's response.",
            required=True,
        ),
    ]

    outputs = [
        Output(display_name="Final Reply", name="final_reply", method="build_reply"),
    ]

    def build_reply(self) -> Message:
        text = final_text(self.agent_message)
        self.status = text
        return Message(text=text)
