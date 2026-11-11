from contextlib import contextmanager
from unittest.mock import Mock

import pytest

from touchtrace.core.orchestration import TouchTrace, gestures


@pytest.fixture
def phone(monkeypatch):
    monkeypatch.setenv("TOUCHTRACE_PHONE_PROFILE", "huawei")
    phone = TouchTrace()
    phone.rig.require_transforms = Mock()
    phone.rig.require_transforms.return_value.pct_to_grbl_mm.side_effect = lambda x,y: (100*x,160*y)
    return phone


def test_path_stays_inside_screen_and_keeps_88_mm(phone):
    start, end = phone.rig.inertial_swipe_path()
    assert start == pytest.approx((50,131.2))
    assert end == pytest.approx((50,43.2))
    phone.rig.require_transforms.return_value.pct_to_grbl_mm.side_effect = lambda x,y: (100*x,100*y)
    with pytest.raises(ValueError, match="88"):
        phone.rig.inertial_swipe_path()


@pytest.mark.parametrize("arg", [None, [], {"bbox":[.1,.1,.2,.2]}, {"direction":"down"}])
def test_rejects_unimplemented_inertial_arguments(phone, arg):
    with pytest.raises(ValueError, match="empty object"):
        phone._validator.parse_step("inertial_swipe", arg)
    assert isinstance(phone._validator.parse_step("inertial_swipe", {}), gestures.InertialSwipe)


@pytest.mark.parametrize("batch", [False, True])
def test_one_prepare_and_observation_for_whole_batch(phone, batch):
    arm = Mock()
    arm._fling_batch_prepared = False
    events = []
    @contextmanager
    def prepare():
        assert not arm._fling_batch_prepared
        events.append("prepare")
        arm._fling_batch_prepared = True
        try:
            yield
        finally:
            arm._fling_batch_prepared = False
    arm.experimental_fling_batch.side_effect = prepare
    arm.experimental_fling_to.return_value = {"override_sent_at_s": .39}
    phone.rig.require_arm = Mock(return_value=arm)
    phone.rig.assert_locked = Mock()
    def observed(act):
        events.append("observe-start")
        result = act()
        events.append("observe-end")
        return result
    phone._observed = observed
    if batch:
        result = phone.sequence([{"tool_name":"inertial_swipe","arg":{}} for _ in range(3)])
        assert "FAIL" not in result
    else:
        phone.inertial_swipe()
    assert events == ["observe-start","prepare","observe-end"]
    assert arm.experimental_fling_to.call_count == (3 if batch else 1)
    assert arm.experimental_fling_to.call_args.args == pytest.approx((50,43.2))
    assert arm.experimental_fling_to.call_args.kwargs == {"profile":"slow_medium_fast"}
