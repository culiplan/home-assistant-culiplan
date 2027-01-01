"""Which linked Culiplan account opens for which Home Assistant user.

The first test links an account over HTTP, as the frontend does. Setting the
user by hand is what hid that accounts were never tied to a person.
"""

from __future__ import annotations

from http import HTTPStatus
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import config_entry_oauth2_flow, issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.culiplan.config_flow import (
    OAuth2FlowHandler,
    MealieOptionsFlow,
)
from custom_components.culiplan.const import CONF_HA_USER_ID, DOMAIN
from custom_components.culiplan.helpers import (
    async_set_account_user,
    async_watch_accounts,
)
from custom_components.culiplan.launch_view import CuliplanLaunchView

FLOW = "custom_components.culiplan.config_flow.OAuth2FlowHandler"


async def _shown(result):
    return result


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
    assert CONF_HA_USER_ID not in entry.data  # shared by the whole home

    # The same administrator links the partner's account: ask who uses it.
    second = await _link(hass, client, no_auth, "account-2")
    assert (second["type"], second["step_id"]) == ("form", "account_user")
    url = f"/api/config/config_entries/flow/{second['flow_id']}"
    same = {CONF_HA_USER_ID: partner.id, "first_account_user": partner.id}
    refused = await (await client.post(url, json=same)).json()
    assert refused["errors"] == {CONF_HA_USER_ID: "same_person"}
    people = {**same, "first_account_user": hass_admin_user.id}

    # Going on, but closing the window before the account is added.
    with patch(
        f"{FLOW}.async_step_mealie_offer",
        lambda self: _shown(self.async_show_form(step_id="mealie_offer")),
    ):
        halfway = await (await client.post(url, json=people)).json()
    assert halfway["step_id"] == "mealie_offer"
    assert (await client.delete(url)).status == HTTPStatus.OK
    assert CuliplanLaunchView(hass)._entry_for_user("kitchen-tablet") is entry
    assert CONF_HA_USER_ID not in entry.data

    second = await _link(hass, client, no_auth, "account-2")
    url = f"/api/config/config_entries/flow/{second['flow_id']}"
    with patch("custom_components.culiplan.async_setup_entry", return_value=True):
        done = await (await client.post(url, json=people)).json()
    assert done["type"] == "create_entry", done

    assert "chosen_users" not in done["result"].get("data", {})
    assert all(
        "chosen_users" not in e.data for e in hass.config_entries.async_entries(DOMAIN)
    )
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
    entry = _entry(hass)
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


def _settings(hass, entry) -> MealieOptionsFlow:
    flow = MealieOptionsFlow()
    flow.hass = hass
    flow.handler = entry.entry_id
    # Newer Home Assistant looks the entry up by the handler and refuses to have
    # it set; before 2024.12 it is a plain attribute.
    if not isinstance(getattr(MealieOptionsFlow, "config_entry", None), property):
        flow.config_entry = entry
    return flow


def _notice(hass):
    return ir.async_get(hass).async_get_issue(DOMAIN, "choose_account_users")


@pytest.mark.asyncio
async def test_two_people_can_swap_accounts(hass):
    a = _entry(hass, ha_user_id="john", token={"access_token": "t"})
    b = _entry(hass, ha_user_id="partner")
    await hass.auth.async_create_user("John")
    with patch.object(hass.auth, "async_get_user", AsyncMock()):
        await async_watch_accounts(hass)
    view = CuliplanLaunchView(hass)

    form = await _settings(hass, a).async_step_init()
    assert CONF_HA_USER_ID in form["data_schema"].schema
    saved = await _settings(hass, a).async_step_init({CONF_HA_USER_ID: "partner"})
    assert saved["type"] == FlowResultType.CREATE_ENTRY
    assert view._entry_for_user("partner") is a
    assert view._entry_for_user("john") is None
    assert _notice(hass)

    await _settings(hass, b).async_step_init({CONF_HA_USER_ID: "john"})
    assert view._entry_for_user("john") is b
    assert a.data[CONF_HA_USER_ID] == "partner"
    assert a.data["token"] == {"access_token": "t"}
    assert _notice(hass) is None


@pytest.mark.asyncio
async def test_removing_an_account_does_not_open_the_other_one(hass):
    """The person who lost their account must not get someone else's."""
    john = await hass.auth.async_create_user("John")
    a = _entry(hass, ha_user_id=john.id)
    b = _entry(hass)
    await async_watch_accounts(hass)
    view = CuliplanLaunchView(hass)
    assert _notice(hass)

    await hass.config_entries.async_remove(a.entry_id)
    assert view._entry_for_user(john.id) is None
    assert view._entry_for_user("partner") is None
    assert _notice(hass)

    # Saving other settings changes nothing; sharing is a clear choice.
    form = await _settings(hass, b).async_step_init()
    assert "share_account" in form["data_schema"].schema
    await _settings(hass, b).async_step_init({"share_account": False})
    assert view._entry_for_user("partner") is None
    await _settings(hass, b).async_step_init({"share_account": True})
    assert view._entry_for_user("partner") is b
    assert _notice(hass) is None


@pytest.mark.asyncio
async def test_two_old_accounts_where_nobody_chose(hass):
    a, b = _entry(hass), _entry(hass)
    await async_watch_accounts(hass)
    await hass.config_entries.async_remove(a.entry_id)
    assert CuliplanLaunchView(hass)._entry_for_user("john") is None
    assert b.data == {"personal": True}


@pytest.mark.asyncio
async def test_disabling_an_account_does_not_open_the_other_one(hass):
    john = await hass.auth.async_create_user("John")
    a = _entry(hass, ha_user_id=john.id)
    b = _entry(hass)
    a.mock_state(hass, ConfigEntryState.LOADED)
    hass.config.components.add(DOMAIN)
    await async_watch_accounts(hass)
    view = CuliplanLaunchView(hass)
    with patch("custom_components.culiplan.async_unload_entry", return_value=True):
        await hass.config_entries.async_set_disabled_by(
            a.entry_id, ConfigEntryDisabler.USER
        )
    assert view._entry_for_user(john.id) is None
    # Choosing someone for the account that is on clears the notice.
    async_set_account_user(hass, b, "partner")
    assert view._entry_for_user("partner") is b
    assert _notice(hass) is None


@pytest.mark.asyncio
async def test_disabling_the_account_without_a_person_clears_the_notice(hass):
    john = await hass.auth.async_create_user("John")
    _entry(hass, ha_user_id=john.id)
    b = _entry(hass)
    b.mock_state(hass, ConfigEntryState.LOADED)
    hass.config.components.add(DOMAIN)
    await async_watch_accounts(hass)
    assert _notice(hass)
    with patch("custom_components.culiplan.async_unload_entry", return_value=True):
        await hass.config_entries.async_set_disabled_by(
            b.entry_id, ConfigEntryDisabler.USER
        )
        await hass.async_block_till_done()
    assert _notice(hass) is None


@pytest.mark.asyncio
async def test_a_deleted_home_assistant_user_leaves_nobody(hass):
    await hass.auth.async_create_user("Owner")  # the first one cannot be removed
    john = await hass.auth.async_create_user("John")
    gone_before = _entry(hass, ha_user_id="deleted-while-culiplan-was-off")
    entry = _entry(hass, ha_user_id=john.id)
    await async_watch_accounts(hass)
    assert CONF_HA_USER_ID not in gone_before.data
    assert entry.data[CONF_HA_USER_ID] == john.id

    await hass.auth.async_remove_user(john)
    await hass.async_block_till_done()
    assert entry.data == {"personal": True}
    assert _notice(hass)


@pytest.mark.asyncio
async def test_signing_in_again_keeps_the_person(hass):
    entry = _entry(hass, ha_user_id="partner", token={"access_token": "old"})
    flow = OAuth2FlowHandler()
    flow.hass = hass
    flow.context = {"source": "reauth", "entry_id": entry.entry_id}
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        result = await flow._async_finish_reconfigure(
            {"token": {"access_token": "new"}}, None
        )
    reload.assert_called_once_with(entry.entry_id)
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_HA_USER_ID] == "partner"
    assert entry.data["token"] == {"access_token": "new"}
