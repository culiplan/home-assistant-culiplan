"""The sign-in survives a lost answer, and stops everything once refused."""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_entry_oauth2_flow as oauth
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.culiplan import async_setup_entry
from custom_components.culiplan import coordinator as coordinator_module
from custom_components.culiplan import sign_in
from custom_components.culiplan.const import DOMAIN
from custom_components.culiplan.launch_view import CuliplanLaunchView

TOKEN_URL = "https://culiplan.test/token"
NEW_TOKEN = {"access_token": "new", "refresh_token": "key-2", "expires_in": 900}
REFUSED = {"error": "invalid_grant"}


@pytest.fixture
def waits():
    """Skip the pauses between attempts and record them."""
    with patch.object(sign_in.asyncio, "sleep", AsyncMock()) as sleep:
        yield sleep


@pytest.fixture
def entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={
            "auth_implementation": DOMAIN,
            "token": {
                "access_token": "old",
                "refresh_token": "key-1",
                "expires_at": 0,
                "expires_in": 900,
            },
        },
    )
    entry.add_to_hass(hass)
    return entry


def _implementation(hass):
    return oauth.LocalOAuth2Implementation(
        hass, DOMAIN, "client", "", "https://culiplan.test/authorize", TOKEN_URL
    )


@pytest.fixture
def session(hass, entry):
    return oauth.OAuth2Session(hass, entry, _implementation(hass))


def _answers(aioclient_mock, *answers):
    """Let the token endpoint give these answers, one per request."""
    left = list(answers)
    sent = []

    async def answer(method, url, data):
        sent.append(data["refresh_token"])
        aioclient_mock.clear_requests()
        this = left.pop(0) if left else {"status": 400, "json": REFUSED}
        if isinstance(this, Exception):
            _next()
            raise this
        aioclient_mock.post(TOKEN_URL, **this)
        response = await aioclient_mock.match_request("post", TOKEN_URL, data=data)
        aioclient_mock.clear_requests()
        _next()
        return response

    def _next():
        aioclient_mock.post(TOKEN_URL, side_effect=answer)

    _next()
    return sent


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lost",
    [
        TimeoutError(),
        aiohttp.ServerDisconnectedError(),
        aiohttp.ClientPayloadError("cut off"),
        {"status": 502},
        {"status": 504},
    ],
)
async def test_a_lost_answer_is_asked_again(
    hass, entry, session, aioclient_mock, waits, lost
):
    """The same key is sent again soon, and the new one is kept."""
    sent = _answers(aioclient_mock, lost, {"json": NEW_TOKEN})

    await sign_in.async_ensure_signed_in(session)

    assert sent == ["key-1", "key-1"]
    assert entry.data["token"]["refresh_token"] == "key-2"
    waits.assert_awaited_once_with(sign_in.REFRESH_RETRY_DELAYS[0])


@pytest.mark.asyncio
async def test_a_repeated_token_is_not_used_too_long(
    entry, session, aioclient_mock, waits
):
    """Its 15 minutes started at the first attempt, not when it arrived."""
    _answers(aioclient_mock, TimeoutError(), {"json": NEW_TOKEN})
    now = dt_util.utcnow().timestamp()
    with patch.object(sign_in, "monotonic", side_effect=[100, 140]):
        await sign_in.async_ensure_signed_in(session)
    assert entry.data["token"]["expires_at"] == pytest.approx(now + 900 - 40, abs=5)
    assert entry.data["token"]["refresh_token"] == "key-2"


def test_every_attempt_starts_while_culiplan_repeats_its_answer():
    """Culiplan repeats a lost answer for 60 seconds."""
    delays = sign_in.REFRESH_RETRY_DELAYS
    assert sign_in.REFRESH_TIMEOUT * len(delays) + sum(delays) < 60


@pytest.mark.asyncio
async def test_a_hanging_answer_is_given_up(session):
    """Home Assistant would wait 5 minutes and keep every other request waiting."""

    async def hang(_token):
        await asyncio.Event().wait()

    session.implementation.async_refresh_token = AsyncMock(side_effect=hang)
    with (
        patch.object(sign_in, "REFRESH_TIMEOUT", 0.01),
        patch.object(sign_in, "REFRESH_RETRY_DELAYS", (0, 0)),
        pytest.raises(ConfigEntryNotReady),
    ):
        await sign_in.async_ensure_signed_in(session)
    assert session.implementation.async_refresh_token.await_count == 3


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (400, ConfigEntryAuthFailed),
        (401, ConfigEntryAuthFailed),
        (408, ConfigEntryNotReady),
        (429, ConfigEntryNotReady),
        (503, ConfigEntryNotReady),
    ],
)
async def test_a_clear_answer_is_not_asked_again(
    session, aioclient_mock, waits, status, expected
):
    sent = _answers(aioclient_mock, {"status": status, "json": REFUSED})
    with pytest.raises(expected):
        await sign_in.async_ensure_signed_in(session)
    assert len(sent) == 1
    waits.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_refused_key_is_sent_once_by_the_whole_integration(
    hass, entry, aioclient_mock, waits
):
    """Set up, let the key be refused, then let hours pass and use everything."""
    valid = {**entry.data["token"], "expires_at": dt_util.utcnow().timestamp() + 900}
    hass.config_entries.async_update_entry(entry, data={**entry.data, "token": valid})
    aioclient_mock.get("https://culiplan.com", status=500)
    calls = _answers(aioclient_mock)
    sio = MagicMock(connect=AsyncMock(), disconnect=AsyncMock())
    sio.event = lambda **_k: (
        lambda handler: handlers.setdefault(handler.__name__, handler)
    )
    sio.on = lambda *_a, **_k: lambda handler: handler
    handlers = {}
    component = "custom_components.culiplan"
    with (
        patch.object(
            oauth,
            "async_get_config_entry_implementation",
            AsyncMock(return_value=_implementation(hass)),
        ),
        patch.object(
            coordinator_module.CuliplanCoordinator,
            "_async_update_data",
            AsyncMock(return_value={}),
        ),
        patch.object(coordinator_module.socketio, "AsyncClient", return_value=sio),
        patch.object(coordinator_module, "_RECONNECT_INITIAL_DELAY", 0),
        patch(f"{component}._async_register_sidebar_panel", AsyncMock()),
        patch(f"{component}._async_register_lovelace_resources", AsyncMock()),
        patch(f"{component}._async_sync_custom_sentences", AsyncMock()),
        patch(f"{component}._register_intents", AsyncMock()),
        patch(f"{component}.FirstWeekHint", return_value=AsyncMock()),
        patch.object(entry, "async_start_reauth") as start_reauth,
        patch.object(hass.config_entries, "async_forward_entry_setups", AsyncMock()),
    ):
        entry.mock_state(hass, ConfigEntryState.SETUP_IN_PROGRESS)
        assert await async_setup_entry(hass, entry)
        coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
        client = hass.data[DOMAIN][entry.entry_id]["client"]
        expired = {**valid, "expires_at": 0}
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, "token": expired}
        )

        await handlers["disconnect"]("transport close")
        await coordinator._reconnect_task
        for hours in range(1, 6):
            async_fire_time_changed(hass, dt_util.utcnow() + timedelta(hours=hours))
            await hass.async_block_till_done()
        with pytest.raises(ConfigEntryAuthFailed):
            await client.async_get_meal_plans()

        assert calls == ["key-1"]
        assert coordinator.signed_out
        assert coordinator.last_update_success is False
        start_reauth.assert_called_with(hass)  # HA 2026.10 asks for it as well
        await entry._async_process_on_unload(hass)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "status", "code", "asks"),
    [
        (ConfigEntryAuthFailed("refused"), 503, "token_expired", 1),
        (ConfigEntryNotReady("offline"), 502, "network_error", 0),
    ],
)
async def test_panel_only_asks_to_sign_in_again_when_refused(error, status, code, asks):
    """Without a connection the panel says so, instead of asking to link again."""
    entry = MagicMock()
    entry.state = ConfigEntryState.LOADED
    view = CuliplanLaunchView(MagicMock())
    module = "custom_components.culiplan.launch_view"
    with (
        patch.object(view, "_entry_for_user", return_value=entry),
        patch(
            f"{module}.config_entry_oauth2_flow",
            MagicMock(async_get_config_entry_implementation=AsyncMock()),
        ),
        patch(f"{module}.async_ensure_signed_in", AsyncMock(side_effect=error)),
    ):
        response = await view.get(MagicMock())
    assert response.status == status
    assert json.loads(response.text)["error"] == code
    assert entry.async_start_reauth.call_count == asks
