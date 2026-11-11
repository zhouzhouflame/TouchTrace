"""Huawei navigation recipes and explicit, calibration-bound verification.

Settings select a recipe, not a promise that it works on a particular phone.
Each operation is enabled for callers only after an operator tests and confirms
it on the current calibration. System screenshot/clipboard bridges are separate.
"""

import hashlib
import json
import math
import secrets
import time
from pathlib import Path
from typing import Literal, TypedDict, cast

from touchtrace.common import paths
from touchtrace.core.orchestration import gestures

NAV_ACTIONS = ("home_screen", "go_back", "recent_apps")


class HuaweiSettings(TypedDict):
    navigation: Literal["unconfigured", "gestures", "buttons"]
    back_side: Literal["left", "right"]
    button_y: float
    back_x: float
    home_x: float
    recent_x: float
    screen_awake: bool  # Legacy saved setting; no longer a readiness requirement.
    preparation_confirmed: bool


class HuaweiPhone:
    def __init__(self):
        self.settings: HuaweiSettings = {
            "navigation": "unconfigured",
            "back_side": "left",
            "button_y": 0.97,
            "back_x": 0.25,
            "home_x": 0.5,
            "recent_x": 0.75,
            "screen_awake": False,
            "preparation_confirmed": False,
        }
        self.verified: dict[str, str] = {}
        self.pending: dict[str, tuple[str, str, float]] = {}
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.settings = self.validate(saved)
        except (OSError, ValueError, TypeError):
            pass

    @property
    def path(self) -> Path:
        return paths.calibration_dir() / "phone.json"

    @staticmethod
    def validate(body: object) -> HuaweiSettings:
        if not isinstance(body, dict):
            raise ValueError("Phone settings must be an object")
        if body.get("navigation") not in ("unconfigured", "gestures", "buttons"):
            raise ValueError("Choose unconfigured, gestures or buttons navigation")
        if body.get("back_side") not in ("left", "right"):
            raise ValueError("Back gesture side must be left or right")
        if type(body.get("screen_awake")) is not bool:
            raise ValueError("Confirm whether the phone stays unlocked and awake")
        result = {key: body[key] for key in ("navigation", "back_side", "screen_awake")}
        prepared = body.get("preparation_confirmed", body["screen_awake"])
        if type(prepared) is not bool:
            raise ValueError("preparation_confirmed must be boolean")
        result["preparation_confirmed"] = prepared
        for key in ("button_y", "back_x", "home_x", "recent_x"):
            value = body.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{key} must be between 0.01 and 0.99")
            if not 0.01 <= value <= 0.99 or not math.isfinite(value):
                raise ValueError(f"{key} must be between 0.01 and 0.99")
            result[key] = float(value)
        return cast(HuaweiSettings, result)

    def configure(self, body: object) -> None:
        settings = self.validate(body)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        from touchtrace.common.logger import write_json_atomic

        write_json_atomic(self.path, dict(settings))
        self.settings = settings
        self.invalidate()

    def invalidate(self) -> None:
        self.verified.clear()
        self.pending.clear()

    def fingerprint(self, rig) -> str:
        return hashlib.sha256(
            json.dumps(
                [self.settings, rig.calibration.to_dict()],
                sort_keys=True,
            ).encode()
        ).hexdigest()

    def capabilities(self, rig) -> dict:
        fingerprint = self.fingerprint(rig)
        enabled = {
            action: rig.huawei_validated and self.verified.get(action) == fingerprint
            for action in NAV_ACTIONS
        }
        return {
            "profile": "huawei",
            "settings": dict(self.settings),
            "verified": enabled,
            "camera_observation": rig.hardware_ready,
            "system_screenshot": "manual_calibration_upload_only",
            "clipboard": "unconfigured",
            "automatic_unlock": "unconfigured",
            "force_quit": "unconfigured",
        }

    def recipe(self, action: str) -> tuple[gestures.Gesture, ...]:
        if action not in NAV_ACTIONS:
            raise ValueError("Unsupported Huawei navigation action")
        mode = self.settings["navigation"]
        if mode == "unconfigured":
            raise RuntimeError(
                "System navigation is not adapted for Huawei yet — configure and verify it in setup."
            )
        if mode == "buttons":
            x = {
                "home_screen": self.settings["home_x"],
                "go_back": self.settings["back_x"],
                "recent_apps": self.settings["recent_x"],
            }[action]
            y = self.settings["button_y"]
            return (gestures.Tap([x - 0.005, y - 0.005, x + 0.005, y + 0.005]),)
        if action == "home_screen":
            return (gestures.Swipe([0.45, 0.965, 0.55, 0.975], "up", "l", "medium"),)
        if action == "recent_apps":
            return (
                gestures.Swipe(
                    [0.45, 0.965, 0.55, 0.975], "up", "m", "slow", end_dwell=0.7
                ),
            )
        left = self.settings["back_side"] == "left"
        bbox = [0.015, 0.45, 0.025, 0.55] if left else [0.975, 0.45, 0.985, 0.55]
        return (
            gestures.Swipe(
                bbox, "right" if left else "left", "m", "slow", start_dwell=0.15
            ),
        )

    def require_verified(self, action: str, rig) -> None:
        self.recipe(action)
        if not self.capabilities(rig)["verified"][action]:
            raise RuntimeError(
                f"Huawei {action} has not been verified for this calibration. Test it in setup first."
            )

    def record_test(self, action: str, rig) -> str:
        token = secrets.token_urlsafe(18)
        self.pending[action] = (token, self.fingerprint(rig), time.monotonic())
        return token

    def confirm(self, action: str, token: str, rig) -> None:
        pending = self.pending.pop(action, None)
        if not pending or not secrets.compare_digest(pending[0], token):
            raise ValueError("Run this navigation test before confirming it")
        if (
            not rig.huawei_validated
            or pending[1] != self.fingerprint(rig)
            or time.monotonic() - pending[2] > 300
        ):
            raise ValueError(
                "Settings, calibration or verification window changed; test again"
            )
        self.verified[action] = pending[1]
