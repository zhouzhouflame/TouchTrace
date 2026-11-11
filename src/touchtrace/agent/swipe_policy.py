"""Keep long screen swipes from losing their distance at a clamped endpoint."""

from copy import deepcopy

from touchtrace.common.gesture_vocab import SWIPE_DISTANCES

SCREEN_MARGIN = 0.04


def prepare_long_swipe(arguments: dict) -> tuple[dict, str | None]:
    """Relocate only a clipped long-swipe origin and slow its physical stroke.

    Short strokes preserve their chosen origin and speed. No pressure/PWM,
    device calibration or shared iOS gesture recipes are changed.
    """
    if arguments.get("size", "m") not in ("xl", "xxl"):
        return deepcopy(arguments), None
    result = deepcopy(arguments)
    distance = SWIPE_DISTANCES[result["size"]]
    left, top, right, bottom = result["bbox"]
    center = [(left + right) / 2, (top + bottom) / 2]
    direction = result["direction"]
    axis = 0 if direction in ("left", "right") else 1
    sign = -1 if direction in ("left", "up") else 1
    original = center[axis]
    # The server clips endpoints to [0,1]. Move the start instead, preserving
    # the requested distance while leaving clearance at both glass edges.
    if sign < 0:
        center[axis] = max(original, distance + SCREEN_MARGIN)
    else:
        center[axis] = min(original, 1 - SCREEN_MARGIN - distance)
    if center[axis] != original:
        x, y = center
        half_x = min(0.01, x / 2, (1 - x) / 2)
        half_y = min(0.01, y / 2, (1 - y) / 2)
        result["bbox"] = [
            round(x - half_x, 6),
            round(y - half_y, 6),
            round(x + half_x, 6),
            round(y + half_y, 6),
        ]
    result["speed"] = "slow"
    if result == arguments:
        return result, None
    endpoint = list(center)
    endpoint[axis] += sign * distance
    note = (
        f"Long swipe: start=({center[0]:.3f},{center[1]:.3f}), "
        f"end=({endpoint[0]:.3f},{endpoint[1]:.3f}), "
        f"distance={distance:.0%} of screen {'width' if axis == 0 else 'height'}, speed=slow. "
        "The origin/speed were adjusted before execution; no extra swipe was added."
    )
    return result, note


def prepare_swipe_call(name: str, arguments: dict) -> tuple[dict, str | None]:
    if name == "swipe":
        return prepare_long_swipe(arguments)
    result = deepcopy(arguments)
    notes = []
    if name == "sequence":
        for index, action in enumerate(result["actions"]):
            if action["tool_name"] == "swipe":
                action["arg"], note = prepare_long_swipe(action["arg"])
                if note:
                    notes.append(f"Sequence action {index + 1}: {note}")
    return result, "\n".join(notes) or None
