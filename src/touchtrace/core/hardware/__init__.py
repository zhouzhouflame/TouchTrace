"""Physical device control for TouchTrace.

GRBL stylus arm, OpenCV camera, and AssistiveTouch screenshot pipeline.
Knows nothing about the bridge, calibration, orchestration, or server
layers (enforced by tests/test_architecture.py). Two leaf dependencies
are deliberate: the exposure/focus policies consume ``core.vision``'s
pure quality metrics, and coordinate contracts come from
``core.geometry``.
"""

from touchtrace.core.hardware.arm import StylusArm
from touchtrace.core.hardware.camera import Camera
from touchtrace.core.hardware.grbl import detect_grbl
from touchtrace.core.hardware.iphone import AssistiveTouch
from touchtrace.core.hardware.solenoid import Solenoid

__all__ = [
    "StylusArm",
    "Solenoid",
    "Camera",
    "AssistiveTouch",
    "detect_grbl",
]
