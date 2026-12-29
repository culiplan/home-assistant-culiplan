"""Which linked Culiplan account opens for which Home Assistant user.

The first test links an account over HTTP, as the frontend does. Setting the
user by hand is what hid that accounts were never tied to a person.
"""

from __future__ import annotations

from http import HTTPStatus
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.culiplan.config_flow import (
    OAuth2FlowHandler,
    MealieOptionsFlow,
)
from custom_components.culiplan.const import CONF_HA_USER_ID, DOMAIN
from custom_components.culiplan.launch_view import CuliplanLaunchView

FLOW = "custom_components.culiplan.config_flow.OAuth2FlowHandler"


async def _link(hass, client, no_auth, account_id: str) -> dict:
    """Link an account: start, log in at Culiplan, come back, finish."""
    with (
        patch(f"{FLOW}._fetch_culiplan_account_id", AsyncMock(return_value=account_id)),
        patch("custom_components.culiplan.async_setup_entry", return_value=True),
        patch(
            "homeassistant.helpers.config_entry_oauth2_flow."
            "LocalOAuth2Implementation.async_resolve_external_data",
            AsyncMock(return_value={"access_token": "t", "expires_in": 3600}),
        ),
    ):
        resp = await client.post(
            "/api/config/config_entries/flow",
            json={"handler": DOMAIN},
            headers={"HA-Frontend-Base": "https://example.com"},
        )
        assert resp.status == HTTPStatus.OK, await resp.text()
        flow = await resp.json()
        assert flow["type"] == "external", flow
        state = config_entry_oauth2_flow._encode_jwt(  # noqa: SLF001
            hass,
            {
                "flow_id": flow["flow_id"],
                "redirect_uri": "https://example.com/auth/external/callback",
            },
        )
        back = await no_auth.get(f"/auth/external/callback?code=abc&state={state}")
        assert back.status == HTTPStatus.OK
        resp = await client.post(
            f"/api/config/config_entries/flow/{flow['flow_id']}", json={}
        )
        return await resp.json()


@pytest.mark.asyncio
async def test_accounts_are_tied_to_people(
    hass, hass_client, hass_client_no_auth, hass_admin_user
):
    # The panel's own dependencies (frontend, conversation) are not needed here.
    hass.config.components.update({"frontend", "conversation"})
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "config", {})
    assert await async_setup_component(hass, "application_credentials", {})
    client, no_auth = await hass_client(), await hass_client_no_auth()
    partner = await hass.auth.async_create_user("Partner")

    first = await _link(hass, client, no_auth, "account-1")
    assert first["type"] == "create_entry", first
    [entry] = hass.config_entries.async_entries(DOMAIN)
    assert entry.data[CONF_HA_USER_ID] == hass_admin_user.id

    # The same administrator links the partner's account: ask who uses it.
    second = await _link(hass, client, no_auth, "account-2")
    assert (second["type"], second["step_id"]) == ("form", "account_user")
    url = f"/api/config/config_entries/flow/{second['flow_id']}"
    taken = await (
        await client.post(url, json={CONF_HA_USER_ID: hass_admin_user.id})
    ).json()
    assert taken["errors"] == {CONF_HA_USER_ID: "user_has_account"}
    with patch("custom_components.culiplan.async_setup_entry", return_value=True):
        done = await (await client.post(url, json={CONF_HA_USER_ID: partner.id})).json()
    assert done["type"] == "create_entry", done

    view = CuliplanLaunchView(hass)
    assert view._entry_for_user(hass_admin_user.id).unique_id == "account-1"
    assert view._entry_for_user(partner.id).unique_id == "account-2"
    assert view._entry_for_user("kitchen-tablet") is None


def _entry(hass, **data) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data=data)
    entry.add_to_hass(hass)
    return entry


@pytest.mark.asyncio
async def test_one_account_is_open_to_the_whole_home(hass):
    entry = _entry(hass, ha_user_id="john")
    view = CuliplanLaunchView(hass)
    assert view._entry_for_user("partner") is entry
    assert view._entry_for_user(None) is entry


@pytest.mark.asyncio
async def test_untagged_accounts_are_never_guessed(hass):
    _entry(hass)
    _entry(hass)
    request = {"hass_user": MagicMock(id="john")}
    resp = await CuliplanLaunchView(hass).get(request)
    assert resp.status == 503
    assert '"choose_account"' in resp.text


@pytest.mark.asyncio
async def test_choose_the_person_in_the_settings(hass):
    user = await hass.auth.async_create_user("Partner")
    other = _entry(hass, ha_user_id="john")
    entry = _entry(hass, token={"access_token": "t"})
    flow = MealieOptionsFlow()
    flow.hass = hass
    flow.handler = entry.entry_id
    flow.__dict__["_config_entry_id"] = entry.entry_id
    try:
        flow.config_entry = entry
    except (AttributeError, ValueError):
        flow._config_entry = entry

    form = await flow.async_step_init()
    assert CONF_HA_USER_ID in form["data_schema"].schema
    taken = await flow.async_step_init({CONF_HA_USER_ID: "john"})
    assert taken["errors"] == {CONF_HA_USER_ID: "user_has_account"}
    saved = await flow.async_step_init({CONF_HA_USER_ID: user.id})
    assert saved["type"] == FlowResultType.CREATE_ENTRY
    assert entry.data == {"token": {"access_token": "t"}, CONF_HA_USER_ID: user.id}
    assert other.data[CONF_HA_USER_ID] == "john"


@pytest.mark.asyncio
async def test_signing_in_again_keeps_the_person(hass):
    entry = _entry(hass, ha_user_id="partner", token={"access_token": "old"})
    flow = OAuth2FlowHandler()
    flow.hass = hass
    flow.context = {"source": "reauth", "entry_id": entry.entry_id}
    with patch.object(flow, "async_update_reload_and_abort") as finish:
        await flow._async_finish_reconfigure({"token": {"access_token": "new"}}, None)
    data = finish.call_args.kwargs["data"]
    assert data[CONF_HA_USER_ID] == "partner"
    assert data["token"] == {"access_token": "new"}
