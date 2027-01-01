"""Cooking step by step, against a server that checks what it is sent.

The server here answers and refuses like ``/api/cooking-sessions`` does: one
session or null, statuses in capitals, a timer needs an id and a "Z" time.
"""

from __future__ import annotations

from datetime import timedelta
import re
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.culiplan.ai.types import PremiumRequiredError
from custom_components.culiplan.const import DOMAIN
from custom_components.culiplan.cooking_services import (
    COOKING_SERVICES,
    async_register_cooking_services,
    async_unregister_cooking_services,
)
from custom_components.culiplan.coordinator import CuliplanCoordinator
from custom_components.culiplan.recipe_timers import EVENT_TIMER_FINISHED


class Server:
    """The part of Culiplan that keeps what is being cooked."""

    def __init__(self) -> None:
        self.session: dict[str, Any] | None = None
        self.recipe = {"id": "r 1", "servings": 4, "instructions": ["a", "b", "c"]}

    async def async_get_cooking_session(self) -> dict[str, Any] | None:
        return self._answer() if self.session else None

    async def async_get(self, path: str) -> Any:
        assert path == "/api/recipes/r%201"
        return self.recipe

    async def async_post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        assert path == "/api/cooking-sessions"
        assert {"recipeId", "servings", "totalSteps"} <= body.keys()
        assert body["surface"] == "HOME_ASSISTANT"
        self.session = {
            **body,
            "id": "s1",
            "currentStep": 0,
            "status": "ACTIVE",
            "timers": [],
        }
        return self._answer()

    async def _patch(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        assert self.session and path == "/api/cooking-sessions/s1"
        assert body.get("status", "ACTIVE") in ("ACTIVE", "PAUSED", "COMPLETED")
        for timer in body.get("timers", []):
            assert timer["id"]
            assert re.fullmatch(r"[\d-]{10}T[\d:.]+Z", timer["startedAt"])
        self.session.update(body)
        answer = self._answer()
        if self.session["status"] == "COMPLETED":
            self.session = None
        return answer

    def _answer(self) -> dict[str, Any]:
        assert self.session
        return {
            **self.session,
            "timers": [
                {**t, "remainingSec": t["durationSec"]} for t in self.session["timers"]
            ],
        }


@pytest.fixture
def server(hass: HomeAssistant) -> Server:
    server = Server()
    entry = MockConfigEntry(domain=DOMAIN, entry_id="e1")
    entry.add_to_hass(hass)
    coordinator = CuliplanCoordinator(hass, server, entry)  # type: ignore[arg-type]
    hass.data[DOMAIN] = {"e1": {"client": server, "coordinator": coordinator}}
    async_register_cooking_services(hass)
    return server


@pytest.fixture
def coordinator(hass: HomeAssistant, server: Server) -> CuliplanCoordinator:
    return hass.data[DOMAIN]["e1"]["coordinator"]


async def _do(hass: HomeAssistant, name: str, **data: Any) -> None:
    await hass.services.async_call(DOMAIN, name, data, blocking=True)


async def _later(hass: HomeAssistant, seconds: int) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def test_cook_a_recipe_from_start_to_end(hass, server, coordinator) -> None:
    events = {
        name: async_capture_events(hass, f"{DOMAIN}_cooking_{name}")
        for name in (
            "session_started",
            "step_advanced",
            "session_paused",
            "session_resumed",
            "session_completed",
        )
    }
    await _do(hass, "start_cooking_mode", recipe_id="r 1")
    assert (server.session["servings"], server.session["totalSteps"]) == (4, 3)
    await _do(hass, "advance_cooking_step")
    await _do(hass, "advance_cooking_step")
    assert coordinator.data["active_cooking_session"]["currentStep"] == 2
    with pytest.raises(HomeAssistantError) as last:
        await _do(hass, "advance_cooking_step")
    assert last.value.translation_key == "cooking_already_last_step"
    await _do(hass, "pause_cooking_mode")
    assert server.session["status"] == "PAUSED"
    await _do(hass, "resume_cooking_mode")
    assert server.session["status"] == "ACTIVE"
    with pytest.raises(HomeAssistantError) as not_paused:
        await _do(hass, "resume_cooking_mode")
    assert not_paused.value.translation_key == "no_paused_cooking_session"
    await _do(hass, "complete_cooking_mode")
    assert server.session is None
    assert coordinator.data["active_cooking_session"] is None
    assert [len(events[name]) for name in events] == [1, 2, 1, 1, 1]


async def test_start_with_servings(hass, server) -> None:
    await _do(hass, "start_cooking_mode", recipe_id="r 1", servings=6)
    assert server.session["servings"] == 6


async def test_a_recipe_without_steps_is_not_started(hass, server) -> None:
    server.recipe["instructions"] = []
    with pytest.raises(HomeAssistantError) as err:
        await _do(hass, "start_cooking_mode", recipe_id="r 1")
    assert err.value.translation_key == "recipe_without_steps"
    assert server.session is None


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("advance_cooking_step", {}),
        ("set_recipe_timer", {"label": "pasta", "duration_sec": 60}),
        ("cancel_recipe_timer", {"label_or_id": "pasta"}),
        ("pause_cooking_mode", {}),
        ("resume_cooking_mode", {}),
        ("complete_cooking_mode", {}),
    ],
)
async def test_nothing_is_being_cooked(hass, server, name, data) -> None:
    with pytest.raises(HomeAssistantError) as err:
        await _do(hass, name, **data)
    assert err.value.translation_key == "no_active_cooking_session"


async def test_a_timer_rings_once(hass, server, coordinator) -> None:
    rings = async_capture_events(hass, EVENT_TIMER_FINISHED)
    await _do(hass, "start_cooking_mode", recipe_id="r 1")
    await _do(hass, "set_recipe_timer", label="pasta", duration_sec=60)
    await _do(hass, "advance_cooking_step")  # the same timer comes along again
    await _later(hass, 30)
    assert rings == []
    await _later(hass, 61)
    await coordinator._refresh_cooking_session()
    await _later(hass, 200)
    assert [ring.data["label"] for ring in rings] == ["pasta"]
    notes = persistent_notification._async_get_or_create_notifications(hass)
    assert [note["message"] for note in notes.values()] == ["The pasta timer is done."]


async def test_setting_a_timer_again_starts_it_over(hass, server) -> None:
    rings = async_capture_events(hass, EVENT_TIMER_FINISHED)
    await _do(hass, "start_cooking_mode", recipe_id="r 1")
    await _do(hass, "set_recipe_timer", label="pasta", duration_sec=60)
    await _do(hass, "set_recipe_timer", label="pasta", duration_sec=600, step_index=1)
    assert [t["durationSec"] for t in server.session["timers"]] == [600]
    await _later(hass, 100)
    assert rings == []
    await _later(hass, 601)
    assert len(rings) == 1


@pytest.mark.parametrize("how", ["cancel", "complete", "elsewhere", "stop"])
async def test_a_stopped_timer_does_not_ring(hass, server, coordinator, how) -> None:
    rings = async_capture_events(hass, EVENT_TIMER_FINISHED)
    await _do(hass, "start_cooking_mode", recipe_id="r 1")
    await _do(hass, "set_recipe_timer", label="pasta", duration_sec=60)
    if how == "cancel":
        with pytest.raises(HomeAssistantError) as err:
            await _do(hass, "cancel_recipe_timer", label_or_id="rice")
        assert err.value.translation_key == "timer_not_found"
        await _do(hass, "cancel_recipe_timer", label_or_id="pasta")
    elif how == "complete":
        await _do(hass, "complete_cooking_mode")
    elif how == "elsewhere":  # finished in the Culiplan app
        server.session = None
        await coordinator._handle_event({"type": "cooking.session.updated", "id": "s1"})
    else:
        await coordinator.async_stop()
    await _later(hass, 100)
    assert rings == []


async def test_a_timer_from_the_app_rings_here(hass, server, coordinator) -> None:
    """Also after a restart: the session is read again on every connection."""
    rings = async_capture_events(hass, EVENT_TIMER_FINISHED)
    server.session = {
        "id": "s1",
        "status": "PAUSED",
        "timers": [
            {"id": "a", "label": "rice", "durationSec": 90},
            {"id": "b", "label": "old", "durationSec": 0},
        ],
    }
    await coordinator._refresh_cooking_session()
    await _later(hass, 91)
    assert [ring.data["label"] for ring in rings] == ["rice"]


async def test_cooking_mode_not_in_the_plan(hass, server, coordinator) -> None:
    refused = PremiumRequiredError("cooking_mode", "https://culiplan.com")
    with (
        patch.object(server, "async_post", AsyncMock(side_effect=refused)),
        patch(
            "custom_components.culiplan.cooking_services.async_create_premium_repair"
        ) as repair,
        pytest.raises(PremiumRequiredError),
    ):
        await _do(hass, "start_cooking_mode", recipe_id="r 1")
    repair.assert_called_once()
    with patch.object(
        server, "async_get_cooking_session", AsyncMock(side_effect=refused)
    ):
        await coordinator._refresh_cooking_session()  # silent
        with pytest.raises(PremiumRequiredError):
            await _do(hass, "advance_cooking_step")


async def test_no_account(hass, server) -> None:
    hass.data[DOMAIN] = {}
    with pytest.raises(HomeAssistantError) as err:
        await _do(hass, "advance_cooking_step")
    assert err.value.translation_key == "not_configured"


def test_register_and_unregister() -> None:
    hass = MagicMock()
    hass.services.has_service.return_value = False
    async_register_cooking_services(hass)
    assert {c.args[1] for c in hass.services.async_register.call_args_list} == set(
        COOKING_SERVICES
    )
    hass.services.has_service.return_value = True
    async_unregister_cooking_services(hass)
    assert hass.services.async_remove.call_count == len(COOKING_SERVICES)
