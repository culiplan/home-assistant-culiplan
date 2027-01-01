"""Services, voice commands and assistant tools use the caller's own account."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import Context
from homeassistant.helpers import intent, llm
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.culiplan import (
    _make_cooking_intent_handler,
    _make_intent_handler,
    _make_pantry_add_intent_handler,
    async_unload_entry,
)
from custom_components.culiplan.ai.types import PremiumRequiredError
from custom_components.culiplan.const import DOMAIN
from custom_components.culiplan.cooking_services import (
    async_register_cooking_services,
)
from custom_components.culiplan.helpers import (
    NoAccountForPersonError,
    async_find_entry_id,
)
from custom_components.culiplan.llm_api import _GetPantryItemsTool
from custom_components.culiplan.services import async_register_services


@pytest.fixture
async def home(hass):
    """Two people with their own account, and a guest without one."""
    people = {n: await hass.auth.async_create_user(n) for n in ("john", "ann", "guest")}
    hass.data[DOMAIN] = {}
    clients = {}
    for name in ("john", "ann"):
        entry = MockConfigEntry(
            domain=DOMAIN, entry_id=name, data={"ha_user_id": people[name].id}
        )
        entry.add_to_hass(hass)
        clients[name] = MagicMock(
            async_get_pantry_items=AsyncMock(return_value=[]),
            async_execute_voice_tool=AsyncMock(
                return_value={"success": True, "message": "ok"}
            ),
        )
        hass.data[DOMAIN][name] = {"client": clients[name], "coordinator": MagicMock()}
    contexts = {n: Context(user_id=u.id) for n, u in people.items()}
    return MagicMock(clients=clients, contexts=contexts, automation=Context())


async def test_everyone_gets_their_own_account(hass, home):
    assert await async_find_entry_id(hass, home.contexts["john"]) == "john"
    assert await async_find_entry_id(hass, home.contexts["ann"]) == "ann"
    with pytest.raises(NoAccountForPersonError):
        await async_find_entry_id(hass, home.contexts["guest"])


async def test_without_a_person_nothing_changes(hass, home):
    system = await hass.auth.async_create_system_user("Add-on")
    for context in (home.automation, None, Context(user_id=system.id)):
        assert await async_find_entry_id(hass, context) == "john"


async def test_without_a_person_the_first_linked_account_wins(hass, home):
    """Not the one that happened to start first after a restart."""
    accounts = hass.data[DOMAIN]
    accounts["john"] = accounts.pop("john")
    assert list(accounts) == ["ann", "john"]
    assert await async_find_entry_id(hass, home.automation) == "john"


async def test_own_account_that_is_not_running_is_not_replaced(hass, home):
    del hass.data[DOMAIN]["ann"]
    assert await async_find_entry_id(hass, home.contexts["ann"]) is None


async def test_one_shared_account_is_for_everybody(hass):
    guest = await hass.auth.async_create_user("guest")
    MockConfigEntry(domain=DOMAIN, entry_id="home").add_to_hass(hass)
    hass.data[DOMAIN] = {"home": {}}
    assert await async_find_entry_id(hass, Context(user_id=guest.id)) == "home"
    hass.data[DOMAIN] = {}
    assert await async_find_entry_id(hass, Context(user_id=guest.id)) is None


async def test_service_uses_the_callers_account(hass, home):
    async_register_services(hass)
    add = "custom_components.culiplan.services._call_pantry_add"
    data = {"name": "Milk"}
    with patch(add, AsyncMock(return_value={})) as call:
        for name in ("ann", "john"):
            await hass.services.async_call(
                DOMAIN, "pantry_add", data, True, home.contexts[name]
            )
            assert call.call_args.args[0] is home.clients[name]
        call.reset_mock()
        with pytest.raises(NoAccountForPersonError):
            await hass.services.async_call(
                DOMAIN, "pantry_add", data, True, home.contexts["guest"]
            )
        call.assert_not_called()


def _intent(hass, context, slots=None) -> intent.Intent:
    slots = {k: {"value": v} for k, v in (slots or {}).items()}
    return intent.Intent(hass, "test", "X", slots, "", context, "nl")


def _said(response) -> str:
    return response.speech["plain"]["speech"]


async def test_voice_uses_the_speakers_account(hass, home):
    # Voice commands are registered once, for the account that was set up last.
    last = hass.config_entries.async_get_entry("ann")
    ask = _make_intent_handler("CuliplanTonightsDinner", last)
    tools = {"CuliplanTonightsDinner": "whats_for_dinner"}
    with patch("custom_components.culiplan._INTENT_TO_TOOL", tools):
        await ask.async_handle(_intent(hass, home.contexts["john"]))
        home.clients["john"].async_execute_voice_tool.assert_awaited_once()
        home.clients["ann"].async_execute_voice_tool.assert_not_awaited()

        # A speaker that does not know who is talking: the first linked account.
        await ask.async_handle(_intent(hass, home.automation))
        assert home.clients["john"].async_execute_voice_tool.await_count == 2
        home.clients["ann"].async_execute_voice_tool.assert_not_awaited()

        text = _said(await ask.async_handle(_intent(hass, home.contexts["guest"])))
    assert "geen Culiplan-account aan jou gekoppeld" in text

    add = _make_pantry_add_intent_handler(last)
    with patch(
        "custom_components.culiplan._call_pantry_add", AsyncMock(return_value={})
    ) as call:
        await add.async_handle(_intent(hass, home.contexts["john"], {"item": "melk"}))
        assert call.call_args.args[0] is home.clients["john"]


async def test_cooking_by_voice_passes_the_speaker_on(hass, home):
    async_register_cooking_services(hass)
    last = hass.config_entries.async_get_entry("ann")
    handler = _make_cooking_intent_handler("CuliplanNextCookingStep", last)
    text = _said(await handler.async_handle(_intent(hass, home.contexts["guest"])))
    assert "geen Culiplan-account aan jou gekoppeld" in text

    home.clients["ann"].async_get_cooking_session = AsyncMock(return_value=None)
    text = _said(await handler.async_handle(_intent(hass, home.contexts["ann"])))
    assert text == "Je bent nu geen recept aan het koken in Culiplan."

    session = "custom_components.culiplan.cooking_services._get_active_session"
    with patch(
        session, AsyncMock(side_effect=PremiumRequiredError("x", "y"))
    ) as active:
        await handler.async_handle(_intent(hass, home.contexts["john"]))
    assert home.clients["john"] in active.call_args.args


async def test_assistant_reads_the_pantry_of_the_person_asking(hass, home):
    def ask(context):
        about = MagicMock(spec=llm.LLMContext, context=context, language="nl")
        return _GetPantryItemsTool()._call(hass, MagicMock(tool_args={}), about)

    await ask(home.contexts["ann"])
    home.clients["ann"].async_get_pantry_items.assert_awaited_once()
    home.clients["john"].async_get_pantry_items.assert_not_awaited()
    with pytest.raises(NoAccountForPersonError):
        await ask(home.contexts["guest"])


async def test_services_stay_for_the_other_account(hass, home):
    async_register_services(hass)
    async_register_cooking_services(hass)
    unload = patch.object(
        hass.config_entries, "async_unload_platforms", AsyncMock(return_value=True)
    )
    with unload:
        await async_unload_entry(hass, hass.config_entries.async_get_entry("john"))
        assert hass.services.has_service(DOMAIN, "pantry_add")
        assert hass.services.has_service(DOMAIN, "advance_cooking_step")
        await async_unload_entry(hass, hass.config_entries.async_get_entry("ann"))
    assert not hass.services.has_service(DOMAIN, "pantry_add")
    assert not hass.services.has_service(DOMAIN, "advance_cooking_step")
