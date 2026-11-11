"""Capability configuration never promotes an untested navigation action."""

import json

import pytest

from touchtrace.core.orchestration import GestureResult, TouchTrace
from touchtrace.core.server.huawei import register
from tests.core.conftest import stream_request


class Routes:
    def __init__(self):
        self.handlers = {}

    def custom_route(self, path, **kwargs):
        def decorate(handler):
            self.handlers[path] = handler
            return handler

        return decorate


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("TOUCHTRACE_PHONE_PROFILE", "huawei")
    phone = TouchTrace()
    phone.rig.huawei_validated = True
    routes = Routes()
    register(routes, phone)
    return routes.handlers, phone


def request(body=None, method="POST"):
    return stream_request(json.dumps(body).encode(), method=method)


@pytest.mark.asyncio
async def test_settings_test_and_confirmation_are_separate(api, mocker):
    routes, phone = api
    settings = {
        **phone.rig.huawei_phone.settings,
        "navigation": "buttons",
        "screen_awake": True,
    }
    response = await routes["/api/huawei/capabilities"](request(settings))
    assert response.status_code == 200
    assert not any(json.loads(response.body)["verified"].values())
    action = {"action": "go_back"}
    response = await routes["/api/huawei/navigation/confirm"](
        request({**action, "test_id": "not-a-test"})
    )
    assert response.status_code == 409
    execute = mocker.patch.object(
        phone, "huawei_navigation", return_value=GestureResult(text="test action")
    )
    response = await routes["/api/huawei/navigation/test"](request(action))
    assert response.status_code == 200
    token = json.loads(response.body)["test_id"]
    execute.assert_called_once_with("go_back", setup_test=True)
    assert not phone.rig.huawei_phone.capabilities(phone.rig)["verified"]["go_back"]
    response = await routes["/api/huawei/navigation/confirm"](
        request({**action, "test_id": token})
    )
    assert response.status_code == 200
    assert json.loads(response.body)["verified"]["go_back"]


@pytest.mark.asyncio
async def test_invalid_navigation_action_never_reaches_hardware(api, mocker):
    routes, phone = api
    execute = mocker.patch.object(phone, "huawei_navigation")
    response = await routes["/api/huawei/navigation/test"](
        request({"action": "force_quit"})
    )
    assert response.status_code == 409
    execute.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", [False, True])
async def test_fling_without_observation_still_holds_lock_and_parks(api, mocker, fails):
    from contextlib import contextmanager, nullcontext
    from unittest.mock import Mock
    routes, phone = api
    lifecycle = []
    @contextmanager
    def engaged():
        lifecycle.append("locked")
        try:
            yield
        finally:
            lifecycle.append("parked")
    mocker.patch.object(phone.rig, "engaged", engaged)
    mocker.patch.object(phone.rig, "require_hardware")
    arm = Mock()
    arm.experimental_fling_batch.side_effect = nullcontext
    def motion(*args, **kwargs):
        assert lifecycle == ["locked"]
        if fails:
            raise RuntimeError("motion failed")
        return {}
    arm.experimental_fling_to.side_effect = motion
    mocker.patch.object(phone.rig, "require_arm", return_value=arm)
    transforms = Mock()
    transforms.pct_to_grbl_mm.side_effect = lambda x, y: (100*x, 160*y)
    mocker.patch.object(phone.rig, "require_transforms", return_value=transforms)
    observed = mocker.patch.object(phone, "_observed")
    response = await routes["/api/huawei/experimental-fling"](request({
        "experiment": "release-during-motion", "profile": "slow_medium_fast",
        "repetitions": 2, "observe": False}))
    assert response.status_code == (409 if fails else 200)
    assert lifecycle == ["locked", "parked"]
    observed.assert_not_called()
    if not fails:
        assert json.loads(response.body)["jpeg"] is None
        assert arm.experimental_fling_to.call_count == 2
        assert arm.experimental_fling_to.call_args.args == pytest.approx((50, 43.2))
