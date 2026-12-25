"""Undo one provable tool-call mistake: a list or object sent as JSON text.

Smaller models often send ``{"questions": "[{...}"}`` where the tool declares an
array, sometimes without the last closing brackets. The client rejects the call
and the model repeats it unchanged until the turn is stopped. Only values the
declared schema already rules out are touched; everything else passes through
byte for byte.
"""

import json
from collections.abc import Mapping

from .json_types import JsonObject, JsonValue, load_json_value

_CONTAINERS: dict[str, type] = {"array": list, "object": dict}
_CLOSERS = {"[": "]", "{": "}"}


ASK_TOOL = "AskUserQuestion"


def repair_tool_input(
    arguments: str, schema: Mapping[str, JsonValue] | None, *, tool: str | None = None
) -> str:
    """Return arguments with text-encoded containers restored to their type."""
    properties = (schema or {}).get("properties")
    if not isinstance(properties, dict):
        return arguments
    try:
        parsed = load_json_value(arguments)
    except json.JSONDecodeError:
        return arguments
    if not isinstance(parsed, dict):
        return arguments

    repaired: list[str] = []
    for key, value in parsed.items():
        kind = _container_type(properties.get(key))
        if kind is None or not isinstance(value, str):
            continue
        container = _decode_container(value)
        if isinstance(container, kind):
            parsed[key] = container
            repaired.append(key)
    asked = False
    if tool == ASK_TOOL:
        fitted = _fit_choices(parsed, properties)
        asked = _drop_repeats(parsed) or fitted
    if not repaired and not asked:
        return arguments
    if len(repaired) == 1 and (schema or {}).get("additionalProperties") is False:
        _return_stray_fields(parsed, properties, repaired[0])
    return json.dumps(parsed)


def _fit_choices(parsed: JsonObject, properties: Mapping[str, JsonValue]) -> bool:
    """Name surplus choices in the question; the dialog rejects a longer list."""
    limit = _choice_limit(properties.get("questions"))
    questions = parsed.get("questions")
    if limit is None or not isinstance(questions, list):
        return False
    changed = False
    for question in questions:
        if not isinstance(question, dict):
            continue
        choices, text = question.get("options"), question.get("question")
        if not isinstance(choices, list) or len(choices) <= limit:
            continue
        labels = [
            str(choice.get("label"))
            for choice in choices[limit:]
            if isinstance(choice, dict) and choice.get("label")
        ]
        question["options"] = choices[:limit]
        if labels and isinstance(text, str):
            question["question"] = f"{text} (You can also type: {', '.join(labels)})"
        changed = True
    return changed


def _drop_repeats(parsed: JsonObject) -> bool:
    """Ask a repeated question once and number repeated choices.

    The dialog rejects two questions, or two choices of one question, with the same
    text.
    """
    questions = parsed.get("questions")
    if not isinstance(questions, list):
        return False
    changed = False
    kept: list[JsonValue] = []
    texts: set[str] = set()
    for question in questions:
        text = question.get("question") if isinstance(question, dict) else None
        if isinstance(text, str) and text in texts:
            changed = True
            continue
        if isinstance(text, str):
            texts.add(text)
        kept.append(question)
        choices = question.get("options") if isinstance(question, dict) else None
        labels: set[str] = set()
        for choice in choices if isinstance(choices, list) else []:
            label = choice.get("label") if isinstance(choice, dict) else None
            if not isinstance(choice, dict) or not isinstance(label, str):
                continue
            unique, number = label, 2
            while unique in labels:
                unique, number = f"{label} ({number})", number + 1
            labels.add(unique)
            if unique != label:
                choice["label"] = unique
                changed = True
    parsed["questions"] = kept
    return changed


def _choice_limit(schema: JsonValue) -> int | None:
    """The declared maximum number of choices per question."""
    for step in ("items", "properties", "options"):
        schema = schema.get(step) if isinstance(schema, dict) else None
    limit = schema.get("maxItems") if isinstance(schema, dict) else None
    return limit if isinstance(limit, int) and limit > 0 else None


def _container_type(schema: JsonValue) -> type | None:
    """Only an unambiguous declaration proves that text is wrong here."""
    declared = schema.get("type") if isinstance(schema, dict) else None
    return _CONTAINERS.get(declared) if isinstance(declared, str) else None


def _decode_container(text: str) -> JsonValue:
    stripped = text.strip()
    if not stripped.startswith(tuple(_CLOSERS)):
        return None
    missing = _missing_closers(stripped)
    if missing is None:
        return None
    try:
        return load_json_value(stripped + missing)
    except json.JSONDecodeError:
        return None


def _missing_closers(text: str) -> str | None:
    """Brackets left open at the end, or None when a value was cut in the middle."""
    open_brackets: list[str] = []
    in_string = escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in _CLOSERS:
            open_brackets.append(_CLOSERS[char])
        elif char in "]}" and (not open_brackets or open_brackets.pop() != char):
            return None
    if in_string:
        return None
    # A bare number or word may itself be cut short: "tim" or 1 of 15.
    if open_brackets and text[-1] not in ']}"':
        cut = text.rstrip().endswith(("true", "false", "null"))
        if not cut:
            return None
    return "".join(reversed(open_brackets))


def _return_stray_fields(
    parsed: JsonObject, properties: Mapping[str, JsonValue], key: str
) -> None:
    """Put a field that fell out of the list's last item back into that item."""
    items = parsed[key]
    declared = properties[key]
    if not isinstance(items, list) or not isinstance(declared, dict) or not items:
        return
    item_schema = declared.get("items")
    fields = item_schema.get("properties") if isinstance(item_schema, dict) else None
    last = items[-1]
    if not isinstance(fields, dict) or not isinstance(last, dict):
        return
    for name in [name for name in parsed if name not in properties]:
        field = fields.get(name)
        if not isinstance(field, dict) or name in last:
            continue
        value = parsed[name]
        if field.get("type") == "boolean" and value in ("true", "false"):
            value = value == "true"
        last[name] = value
        del parsed[name]
