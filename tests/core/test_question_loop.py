"""A rejected question may not hold a task hostage."""

import json
from typing import Any

import pytest

from gravityroute.core.anthropic.models import MessagesRequest
from gravityroute.core.anthropic.question_loop import without_stuck_question_tool
from gravityroute.core.json_types import JsonObject, load_json_value
from gravityroute.core.tool_input_repair import repair_tool_input


def turns(*steps: tuple[str, bool]) -> list[dict[str, Any]]:
    start: dict[str, Any] = {"role": "user", "content": "Make a video"}
    messages = [start]
    for index, (name, is_error) in enumerate(steps):
        call = {"type": "tool_use", "id": f"t{index}", "name": name, "input": {"q": 1}}
        result = {
            "type": "tool_result",
            "tool_use_id": f"t{index}",
            "content": "x",
            "is_error": is_error,
        }
        messages.append({"role": "assistant", "content": [call]})
        messages.append({"role": "user", "content": [result]})
    return messages


def tools_after(messages: list[dict[str, Any]], **extra: object) -> list[str]:
    request = MessagesRequest.model_validate(
        {
            "model": "m",
            "messages": messages,
            "tools": [{"name": "AskUserQuestion"}, {"name": "Edit"}],
            **extra,
        }
    )
    return [tool.name for tool in without_stuck_question_tool(request).tools or []]


ASK = ("AskUserQuestion", True)


def test_question_tool_is_withdrawn_after_three_rejections() -> None:
    assert tools_after(turns(ASK, ASK, ASK)) == ["Edit"]


@pytest.mark.parametrize(
    "steps",
    [
        (),
        (ASK, ASK),
        (ASK, ASK, ("AskUserQuestion", False), ASK),
        (ASK, ASK, ASK, ("Edit", False)),
        (("Edit", True), ("Edit", True), ("Edit", True)),
    ],
)
def test_working_questions_keep_the_tool(steps: tuple[tuple[str, bool], ...]) -> None:
    assert tools_after(turns(*steps)) == ["AskUserQuestion", "Edit"]


def test_new_message_and_forced_question_keep_the_tool() -> None:
    stuck = turns(ASK, ASK, ASK)
    assert len(tools_after([*stuck, {"role": "user", "content": "Go on"}])) == 2
    forced = {"type": "tool", "name": "AskUserQuestion"}
    assert len(tools_after(stuck, tool_choice=forced)) == 2


SCHEMA: JsonObject = {
    "properties": {
        "questions": {
            "type": "array",
            "items": {"properties": {"options": {"type": "array", "maxItems": 4}}},
        }
    }
}


def ask(count: int) -> str:
    options = [{"label": f"c{index}"} for index in range(count)]
    return json.dumps({"questions": [{"question": "Which?", "options": options}]})


def test_surplus_choices_are_named_in_the_question() -> None:
    fixed = load_json_value(repair_tool_input(ask(6), SCHEMA, tool="AskUserQuestion"))
    assert fixed == {
        "questions": [
            {
                "question": "Which? (You can also type: c4, c5)",
                "options": [{"label": f"c{index}"} for index in range(4)],
            }
        ]
    }


def test_choices_that_fit_and_other_tools_are_untouched() -> None:
    assert repair_tool_input(ask(4), SCHEMA, tool="AskUserQuestion") == ask(4)
    assert repair_tool_input(ask(6), SCHEMA, tool="Other") == ask(6)


def test_withdrawn_question_leaves_the_history() -> None:
    steps = (("Edit", False), ASK, ASK, ASK)
    request = MessagesRequest.model_validate(
        {
            "model": "m",
            "messages": turns(*steps),
            "tools": [{"name": "AskUserQuestion"}, {"name": "Edit"}],
        }
    )
    sent = without_stuck_question_tool(request).model_dump_json()
    assert "AskUserQuestion" not in sent
    assert '"t0"' in sent
    assert not any(f'"t{number}"' in sent for number in (1, 2, 3))
    assert "write your questions as normal text" in sent
    assert len(request.messages) == 9


def test_earlier_answered_question_stays_in_the_history() -> None:
    steps = (("AskUserQuestion", False), ASK, ASK, ASK)
    request = MessagesRequest.model_validate(
        {
            "model": "m",
            "messages": turns(*steps),
            "tools": [{"name": "AskUserQuestion"}, {"name": "Edit"}],
        }
    )
    fixed = without_stuck_question_tool(request)
    assert [message.role for message in fixed.messages] == ["user", "assistant", "user"]
    assert '"t0"' in fixed.model_dump_json()


def test_repeated_questions_and_choices_become_unique() -> None:
    same = {"question": "Voice?", "options": [{"label": "a"}, {"label": "a"}]}
    call = json.dumps({"questions": [same, {"question": "Shape?"}, same]})
    fixed = load_json_value(repair_tool_input(call, SCHEMA, tool="AskUserQuestion"))
    assert fixed == {
        "questions": [
            {"question": "Voice?", "options": [{"label": "a"}, {"label": "a (2)"}]},
            {"question": "Shape?"},
        ]
    }
    assert repair_tool_input(call, SCHEMA, tool="Other") == call
