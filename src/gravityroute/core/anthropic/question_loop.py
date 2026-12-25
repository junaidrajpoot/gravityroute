"""Break the loop of a model that repeats a question Claude Code rejects."""

from collections.abc import Sequence

from gravityroute.core.tool_input_repair import ASK_TOOL

from .models import (
    ContentBlockText,
    ContentBlockToolResult,
    ContentBlockToolUse,
    Message,
    MessagesRequest,
)

REJECTIONS = 3
ASK_IN_TEXT = (
    "<system-reminder>The question dialog is not available. If you still need an "
    "answer from the user, write your questions as normal text in your reply and "
    "stop. Otherwise continue with the task.</system-reminder>"
)


def without_stuck_question_tool(request: MessagesRequest) -> MessagesRequest:
    """Withdraw the question tool once its last calls were all rejected.

    The model then has to carry on with the task or ask in plain text. The rejected
    calls leave the history too, because small models copy them even when the tool is
    gone. A single answered question, or any other tool call, resets the count.
    """
    if (
        not request.tools
        or (request.tool_choice or {}).get("name") == ASK_TOOL
        or _rejected_in_a_row(request.messages) < REJECTIONS
    ):
        return request
    kept = [tool for tool in request.tools if tool.name != ASK_TOOL]
    if len(kept) == len(request.tools) or not kept:
        return request
    messages = _without_rejected_questions(request.messages)
    return request.model_copy(update={"tools": kept, "messages": messages})


def _without_rejected_questions(messages: Sequence[Message]) -> list[Message]:
    """Drop the last run of rejected calls and say how to ask instead."""
    count = _rejected_in_a_row(messages)
    dropped: set[str] = set()
    kept: list[Message] = []
    for message in reversed(messages):
        if isinstance(message.content, str):
            kept.append(message)
            continue
        blocks = []
        for block in reversed(message.content):
            if (
                isinstance(block, ContentBlockToolUse)
                and block.name == ASK_TOOL
                and len(dropped) < count
            ):
                dropped.add(block.id)
            else:
                blocks.append(block)
        blocks.reverse()
        kept.append(message.model_copy(update={"content": blocks}))
    kept.reverse()
    cleaned: list[Message] = []
    for message in kept:
        if isinstance(message.content, str):
            cleaned.append(message)
            continue
        blocks = [
            block
            for block in message.content
            if not (
                isinstance(block, ContentBlockToolResult)
                and block.tool_use_id in dropped
            )
        ]
        if any(block.type not in ("thinking", "redacted_thinking") for block in blocks):
            cleaned.append(message.model_copy(update={"content": blocks}))
    note = ContentBlockText(type="text", text=ASK_IN_TEXT)
    if cleaned and cleaned[-1].role == "user":
        last = cleaned.pop()
        content = last.content
        if isinstance(content, str):
            content = [ContentBlockText(type="text", text=content)]
        cleaned.append(last.model_copy(update={"content": [*content, note]}))
    else:
        cleaned.append(Message(role="user", content=[note]))
    return cleaned


def _rejected_in_a_row(messages: Sequence[Message]) -> int:
    failed: dict[str, bool] = {}
    count = 0
    for message in reversed(messages):
        if isinstance(message.content, str):
            if message.role == "user":
                break
            continue
        for block in reversed(message.content):
            if isinstance(block, ContentBlockToolResult):
                failed[block.tool_use_id] = bool(
                    (block.model_extra or {}).get("is_error")
                )
            elif isinstance(block, ContentBlockToolUse):
                if block.name != ASK_TOOL or not failed.get(block.id, False):
                    return count
                count += 1
    return count
