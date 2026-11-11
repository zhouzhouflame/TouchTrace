"""Model-facing gesture schemas and lossless adapters to the original MCP API."""

from copy import deepcopy

PRESS_TOOLS = frozenset({"tap", "double_tap", "long_press"})


def model_tool_schemas(tools: list[dict]) -> list[dict]:
    result = deepcopy(tools)
    for tool in result:
        if tool["name"] != "sequence":
            continue
        tool["description"] = (
            "Batch consecutive grounded gestures with NO PARK or camera capture "
            "between steps; read ONE final view after the whole batch. Choose the "
            "batch length yourself; there is no fixed action-count limit. Decide "
            "when another camera observation is needed. ONE action is valid; "
            "never pad a batch. Only tap, double_tap, long_press, swipe and (when available) inertial_swipe are "
            "allowed tool_name values. Do not invent wait_placeholder or put wait, "
            "peek, navigation or completion tools here. For extra waiting use the "
            "separate top-level wait tool. Each action uses the same "
            "argument object as its standalone tool: "
            '{"tool_name":"tap","arg":{"bbox":[0.2,0.3,0.3,0.4]}} or '
            '{"tool_name":"swipe","arg":{"bbox":[0.4,0.4,0.5,0.5],"direction":"left","size":"m"}}. '
            "inertial_swipe uses an empty arg object {}. Read the attached post-action camera view to check the result."
        )
        tool["input_schema"] = {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "actions": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "tool_name": {
                                "type": "string",
                                "enum": ["tap", "double_tap", "long_press", "swipe"],
                            },
                            "arg": {
                                "type": "object",
                                "additionalProperties": False,
                                "description": "Same argument object as the standalone gesture; direction is required for swipe.",
                                "properties": {
                                    "bbox": {
                                        "type": "array",
                                        "minItems": 4,
                                        "maxItems": 4,
                                        "items": {
                                            "type": "number",
                                            "minimum": 0,
                                            "maximum": 1,
                                        },
                                        "description": "[left, top, right, bottom], left < right and top < bottom",
                                    },
                                    "direction": {
                                        "type": "string",
                                        "enum": ["up", "down", "left", "right"],
                                    },
                                    "size": {
                                        "type": "string",
                                        "enum": ["s", "m", "l", "xl", "xxl"],
                                    },
                                    "speed": {
                                        "type": "string",
                                        "enum": ["slow", "medium", "fast"],
                                    },
                                },
                                "required": ["bbox"],
                            },
                        },
                        "required": ["tool_name", "arg"],
                    },
                }
            },
            "required": ["actions"],
        }
        if any(item["name"] == "inertial_swipe" for item in tools):
            actions = tool["input_schema"]["properties"]["actions"]
            ordinary = actions["items"]
            actions["items"] = {"anyOf": [ordinary, {
                "type": "object", "additionalProperties": False,
                "properties": {
                    "tool_name": {"type": "string", "enum": ["inertial_swipe"]},
                    "arg": {"type": "object", "properties": {}, "additionalProperties": False},
                },
                "required": ["tool_name", "arg"],
            }]}
    return result


def normalize_tool_arguments(name: str, args: dict) -> tuple[dict, str | None]:
    """Unwrap only the exactly equivalent bbox wrapper; never invent geometry."""
    result = deepcopy(args)
    normalized = []
    if (
        name == "sequence"
        and isinstance(result, dict)
        and isinstance(result.get("actions"), list)
    ):
        for index, action in enumerate(result["actions"]):
            if (
                not isinstance(action, dict)
                or not isinstance(action.get("tool_name"), str)
                or action["tool_name"] not in PRESS_TOOLS
            ):
                continue
            value = action.get("arg")
            if isinstance(value, dict) and set(value) == {"bbox"}:
                action["arg"] = value["bbox"]
                normalized.append(index + 1)
    if not normalized:
        return result, None
    return result, (
        f"Executed actions {normalized} using the equivalent native bbox argument. "
        "The bbox values and action order were preserved; this is one batch."
    )
