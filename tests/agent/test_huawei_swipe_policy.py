"""Long swipes must retain their requested travel after screen-edge clamping."""

from copy import deepcopy

import pytest

from touchtrace.agent.swipe_policy import prepare_long_swipe, prepare_swipe_call
from touchtrace.common.gesture_vocab import SWIPE_DISTANCES


@pytest.mark.parametrize("direction", ["left", "right", "up", "down"])
@pytest.mark.parametrize("size", ["xl", "xxl"])
def test_long_stroke_keeps_full_distance_inside_screen(direction, size):
    original = {
        "bbox": [0.48, 0.48, 0.52, 0.52],
        "direction": direction,
        "size": size,
        "speed": "fast",
    }
    saved = deepcopy(original)
    actual, note = prepare_long_swipe(original)
    x = (actual["bbox"][0] + actual["bbox"][2]) / 2
    y = (actual["bbox"][1] + actual["bbox"][3]) / 2
    start = x if direction in ("left", "right") else y
    sign = -1 if direction in ("left", "up") else 1
    end = max(0, min(1, start + sign * SWIPE_DISTANCES[size]))
    assert abs(end - start) == pytest.approx(SWIPE_DISTANCES[size])
    assert 0.039 <= end <= 0.961
    assert all(0 <= coordinate <= 1 for coordinate in actual["bbox"])
    assert actual["speed"] == "slow" and note
    assert original == saved


@pytest.mark.parametrize("size", ["s", "m", "l"])
def test_shorter_anchored_gestures_are_not_rewritten(size):
    args = {
        "bbox": [0.2, 0.3, 0.3, 0.4],
        "direction": "left",
        "size": size,
        "speed": "fast",
    }
    actual, note = prepare_long_swipe(args)
    assert actual == args and note is None


def test_already_sufficient_origin_stays_in_place():
    args = {
        "bbox": [0.84, 0.4, 0.86, 0.6],
        "direction": "left",
        "size": "xl",
        "speed": "slow",
    }
    assert prepare_long_swipe(args) == (args, None)


def test_batch_swipe_changes_do_not_mutate_proposal_or_other_actions():
    args = {
        "actions": [
            {"tool_name": "tap", "arg": [0.2, 0.2, 0.3, 0.3]},
            {
                "tool_name": "swipe",
                "arg": {
                    "bbox": [0.48, 0.48, 0.52, 0.52],
                    "direction": "left",
                    "size": "xl",
                },
            },
        ]
    }
    saved = deepcopy(args)
    result, note = prepare_swipe_call("sequence", args)
    assert args == saved
    assert result["actions"][0] == args["actions"][0]
    assert result["actions"][1]["arg"]["speed"] == "slow"
    assert "Sequence action 2" in note


def test_verified_navigation_is_not_rewritten():
    assert prepare_swipe_call("home_screen", {}) == ({}, None)
