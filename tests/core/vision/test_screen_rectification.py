"""Camera landmarks must occupy the same 0-1 frame used for real touches."""

from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from touchtrace.core.vision.preprocess import rectify_phone_screen


def camera_landmark(mapping, point, shape=(400, 400)):
    height, width = shape
    frame = np.zeros((height, width, 3), dtype=np.uint8)
    camera_point = np.array(mapping) @ np.array([*point, 1.0])
    center = (round(camera_point[0] * width), round(camera_point[1] * height))
    cv2.circle(frame, center, 5, (255, 255, 255), -1)
    return frame


def normalized_landmark(frame):
    mask = cv2.inRange(frame, (150, 150, 150), (255, 255, 255))
    moments = cv2.moments(mask)
    assert moments["m00"] > 0
    return np.array(
        [
            moments["m10"] / moments["m00"] / frame.shape[1],
            moments["m01"] / moments["m00"] / frame.shape[0],
        ]
    )


@pytest.mark.parametrize(
    "mapping",
    [
        [[0.55, -0.13, 0.25], [0.07, 0.70, 0.12]],
        [[0.0, -0.6, 0.8], [0.6, 0.0, 0.2]],
        [[-0.6, 0.08, 0.8], [0.04, 0.7, 0.1]],
    ],
)
@pytest.mark.parametrize(
    "point",
    [
        (0.08, 0.08),
        (0.92, 0.08),
        (0.08, 0.92),
        (0.92, 0.92),
        (0.5, 0.5),
        (0.5, 0.97),
    ],
)
def test_rotation_shear_and_mirroring_preserve_screen_coordinates(mapping, point):
    frame = camera_landmark(mapping, point)
    original = frame.copy()
    affine = np.array(mapping)
    transforms = SimpleNamespace(pct_to_cam=affine)

    output = rectify_phone_screen(frame, transforms, max_long_edge=250)

    np.testing.assert_allclose(normalized_landmark(output), point, atol=0.008)
    assert max(output.shape[:2]) <= 250
    np.testing.assert_array_equal(frame, original)
    np.testing.assert_array_equal(affine, mapping)


def test_partial_visibility_keeps_missing_screen_area_instead_of_recentering():
    mapping = [[0.9, 0, -0.3], [0, 0.8, 0.1]]
    point = (0.7, 0.4)
    frame = camera_landmark(mapping, point)

    output = rectify_phone_screen(frame, SimpleNamespace(pct_to_cam=mapping))

    np.testing.assert_allclose(normalized_landmark(output), point, atol=0.008)
    assert not np.any(output[:, :90])


def test_no_calibration_leaves_frame_untouched():
    frame = np.zeros((20, 30, 3), np.uint8)
    assert rectify_phone_screen(frame, None) is frame


@pytest.mark.parametrize(
    "mapping",
    [
        [[0, 0, 0], [0, 0.6, 0]],
        [[0.5, 0.5, 0], [0.5, 0.5, 0]],
        [[float("nan"), 0, 0], [0, 0.6, 0]],
        [[1, 0], [0, 1]],
    ],
)
def test_invalid_geometry_is_not_presented_as_a_valid_screen_view(mapping):
    with pytest.raises(ValueError, match="mapping"):
        rectify_phone_screen(
            np.zeros((100, 100, 3), np.uint8), SimpleNamespace(pct_to_cam=mapping)
        )


def test_screen_outside_frame_is_rejected():
    with pytest.raises(ValueError, match="overlap"):
        rectify_phone_screen(
            np.zeros((100, 100, 3), np.uint8),
            SimpleNamespace(pct_to_cam=[[0.5, 0, 2], [0, 0.5, 2]]),
        )


@pytest.mark.parametrize("cap", [1, 2, 40, 400])
def test_image_size_stays_nonempty_and_within_the_requested_cap(cap):
    output = rectify_phone_screen(
        np.full((900, 700, 3), 200, np.uint8),
        SimpleNamespace(pct_to_cam=[[1, 0, 0], [0, 1, 0]]),
        max_long_edge=cap,
    )
    assert 1 <= min(output.shape[:2]) <= max(output.shape[:2]) <= cap
    assert np.all(output == 200)


@pytest.mark.parametrize("cap", [0, -1])
def test_invalid_image_cap_is_rejected(cap):
    with pytest.raises(ValueError, match="positive"):
        rectify_phone_screen(
            np.zeros((20, 30, 3), np.uint8),
            SimpleNamespace(pct_to_cam=[[1, 0, 0], [0, 1, 0]]),
            max_long_edge=cap,
        )
