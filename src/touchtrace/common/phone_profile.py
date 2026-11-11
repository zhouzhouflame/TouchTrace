"""Phone profile selected at process startup, independently of model settings."""

import os

HUAWEI_UNAVAILABLE_TOOLS = frozenset(
    {
        "screenshot",
        "send_to_clipboard",
        "unlock_phone",
        "force_quit",
    }
)

HUAWEI_TOOL_DESCRIPTIONS = {
    "home_screen": "Return to the Huawei home screen using the navigation recipe verified in setup. Check phone_capabilities first; an unverified operation is rejected. Read the attached camera view to confirm the result.",
    "go_back": "Go back using the Huawei navigation recipe verified in setup. Check phone_capabilities first; an unverified operation is rejected. Read the attached camera view to confirm the result.",
    "recent_apps": "Open Huawei recent tasks using the navigation recipe verified in setup. This does not close or force-stop an app. Check phone_capabilities first and read the attached camera view.",
    "phone_capabilities": "Read the Huawei phone's configured and verified capabilities before using system navigation. Camera images and basic touches do not imply screenshot, clipboard or automatic unlock support.",
    "sequence": "Run consecutive grounded basic touch actions on the Huawei phone. Choose how many actions to include; there is no fixed batch-size limit. The stylus lifts and moves directly between targets without parking or camera captures. After the whole batch, park and return one final camera view. Allowed tool_name values: tap, double_tap, long_press, swipe, inertial_swipe (arg={}). System clipboard transfer is unavailable.",
}


def is_huawei() -> bool:
    return os.environ.get("TOUCHTRACE_PHONE_PROFILE") == "huawei"


def require_ios(operation: str) -> None:
    if is_huawei():
        raise RuntimeError(
            f"{operation} is not adapted for Huawei yet. "
            "Use camera observation and basic tap/swipe tools."
        )
