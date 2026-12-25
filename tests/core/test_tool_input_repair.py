"""Text-encoded lists and objects are restored; correct calls are untouched."""

import json

import pytest

from gravityroute.core.json_types import JsonObject, load_json_value
from gravityroute.core.tool_input_repair import repair_tool_input

QUESTION: JsonObject = {
    "question": 'Run "ffmpeg [x]" now?',
    "header": "Permission",
    "options": [
        {"label": "Yes", "description": "Run it"},
        {"label": "No", "description": "Find an alternative"},
    ],
}
SCHEMA: JsonObject = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "header": {"type": "string"},
                    "options": {"type": "array"},
                    "multiSelect": {"type": "boolean"},
                },
            },
        },
        "metadata": {"type": "object"},
        "note": {"type": "string"},
        "either": {"type": ["string", "array"]},
        "any": {"anyOf": [{"type": "string"}, {"type": "array"}]},
    },
}


@pytest.mark.parametrize("missing", ["", "]", "}]", "]}]", "}]}]"])
def test_text_list_is_restored_even_without_its_last_brackets(missing: str) -> None:
    text = json.dumps([QUESTION]).removesuffix(missing)
    repaired = repair_tool_input(json.dumps({"questions": text}), SCHEMA)
    assert json.loads(repaired) == {"questions": [QUESTION]}


def test_field_that_fell_out_of_the_list_goes_back() -> None:
    sent = {"questions": json.dumps([QUESTION])[:-1], "multiSelect": "false"}
    repaired = load_json_value(repair_tool_input(json.dumps(sent), SCHEMA))
    assert repaired == {"questions": [{**QUESTION, "multiSelect": False}]}


def test_text_object_is_restored() -> None:
    sent = json.dumps({"metadata": '{"source": "x"'})
    assert json.loads(repair_tool_input(sent, SCHEMA)) == {"metadata": {"source": "x"}}


@pytest.mark.parametrize(
    "arguments",
    [
        json.dumps({"questions": [QUESTION]}, indent=1),
        '{"note":"[1, 2]"}',
        '{"either":"[1, 2]"}',
        '{"any":"[1, 2]"}',
        '{"unknown":"[1, 2]"}',
        '{"questions":"{\\"question\\": 1}"}',
        '{"questions":"plain words"}',
        '{"questions":"[{\\"question\\": \\"cut in the mid"}',
        '{"questions":"[1, 1"}',
        '{"questions":"[1, "}',
        '{"questions":"[1]]"}',
        '{"questions":"[1}"}',
        '{"questions":',
        "[]",
        "null",
        "",
    ],
)
def test_everything_else_passes_through_unchanged(arguments: str) -> None:
    assert repair_tool_input(arguments, SCHEMA) == arguments


def test_tool_without_a_schema_is_unchanged() -> None:
    assert repair_tool_input('{"questions":"[1]"}', None) == '{"questions":"[1]"}'
