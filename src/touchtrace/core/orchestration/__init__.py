"""Orchestration layer for TouchTrace.

Three parts, one lock: :class:`HardwareRig` owns devices, calibration,
lifecycle, and the busy lock; :class:`Perception` owns detectors and
frame acquisition; :class:`TouchTrace` is the facade composing both and
exposing the agent-facing tool operations. Image-output helpers
(drawing, encoding, watermarking) live in touchtrace.core.vision.render.
"""

from touchtrace.core.orchestration.observation import GestureResult, ViewResult
from touchtrace.core.orchestration.orchestrator import TouchTrace
from touchtrace.core.orchestration.perception import Perception
from touchtrace.core.orchestration.rig import HardwareRig

__all__ = ["GestureResult", "HardwareRig", "Perception", "TouchTrace", "ViewResult"]
