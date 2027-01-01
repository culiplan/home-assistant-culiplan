"""Tests for CuliplanApiClient — HTTP plumbing, response normalisation,
401 → reauth, 403 → typed PremiumRequiredError mapping.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp import ClientSession
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError

from custom_components.culiplan.ai.types import PremiumRequiredError
from custom_components.culiplan.api import CuliplanApiClient


# ─── Helpers ──────────────────────────────────────────────────────────────────


def _make_resp(
    status: int = 200,
    json_payload: Any = None,
    raise_for_status: bool = False,
    text: str = "",
) -> MagicMock:
    resp = MagicMock()
    resp.status = status
    resp.ok = 200 <= status < 300
    resp.json = AsyncMock(return_value=json_payload)
    resp.text = AsyncMock(return_value=text)
    resp.raise_for_status = MagicMock(
        side_effect=Exception(f"HTTP {status}") if raise_for_status else None
    )
    resp.__aenter__ = AsyncMock(return_value=resp)
    resp.__aexit__ = AsyncMock(return_value=False)
    return resp


def _make_client(method: str, resp: MagicMock) -> CuliplanApiClient:
    session = MagicMock(spec=ClientSession)
    setattr(session, method, MagicMock(return_value=resp))
    return CuliplanApiClient(session=session, access_token="tok")


# ─── 401 → ConfigEntryAuthFailed ─────────────────────────────────────────────


class TestAuthFailure:
    @pytest.mark.asyncio
    async def test_401_get_raises_auth_failed(self):
        client = _make_client("get", _make_resp(status=401))
        with pytest.raises(ConfigEntryAuthFailed):
            await client.async_get_user()

    @pytest.mark.asyncio
    async def test_401_post_raises_auth_failed(self):
        client = _make_client("post", _make_resp(status=401))
        with pytest.raises(ConfigEntryAuthFailed):
            await client.async_post("/api/x", {})

    @pytest.mark.asyncio
    async def test_401_patch_raises_auth_failed(self):
        client = _make_client("patch", _make_resp(status=401))
        with pytest.raises(ConfigEntryAuthFailed):
            await client.async_update_shopping_item("list1", "item1", True)

    @pytest.mark.asyncio
    async def test_401_delete_raises_auth_failed(self):
        client = _make_client("delete", _make_resp(status=401))
        with pytest.raises(ConfigEntryAuthFailed):
            await client.async_remove_shopping_item("list1", "item1")


# ─── 403 typed error mapping (task-1416) ─────────────────────────────────────


class TestPremiumRequired:
    @pytest.mark.asyncio
    async def test_403_premium_required_raises_typed(self):
        resp = _make_resp(
            status=403,
            json_payload={
                "error": "premium_required",
                "feature": "ai.suggestion",
                "upgradeUrl": "https://culiplan.com/premium?source=ha",
            },
        )
        client = _make_client("post", resp)
        with pytest.raises(PremiumRequiredError) as excinfo:
            await client.async_post("/api/x", {})
        assert excinfo.value.feature == "ai.suggestion"
        assert "culiplan.com" in excinfo.value.upgrade_url

    @pytest.mark.asyncio
    async def test_reading_and_changing_map_it_too(self):
        refused = {"error": "premium_required", "feature": "cooking.session"}
        resp = _make_resp(status=403, json_payload=refused)
        with pytest.raises(PremiumRequiredError):
            await _make_client("get", resp).async_get_cooking_session()
        with pytest.raises(PremiumRequiredError):
            await _make_client("patch", resp)._patch("/api/cooking-sessions/s1", {})

    @pytest.mark.asyncio
    async def test_403_non_premium_raises_homeassistant_error(self):
        resp = _make_resp(
            status=403,
            json_payload={"error": "forbidden_scope"},
        )
        client = _make_client("post", resp)
        with pytest.raises(HomeAssistantError):
            await client.async_post("/api/x", {})

    @pytest.mark.asyncio
    async def test_403_unparseable_body_raises_homeassistant_error(self):
        resp = _make_resp(status=403, json_payload=None)
        resp.json = AsyncMock(side_effect=Exception("invalid json"))
        client = _make_client("post", resp)
        with pytest.raises(HomeAssistantError):
            await client.async_post("/api/x", {})


# ─── Response normalisation ──────────────────────────────────────────────────


class TestMealPlansNormalisation:
    @pytest.mark.asyncio
    async def test_bare_list_returned_as_is(self):
        bare = [{"id": "p1", "name": "P", "slots": []}]
        client = _make_client("get", _make_resp(json_payload=bare))
        result = await client.async_get_meal_plans()
        assert result == bare

    @pytest.mark.asyncio
    async def test_grouped_dict_flattens_into_single_plan(self):
        grouped = {
            "2026-06-07": {
                "dinner": [
                    {
                        "id": "e1",
                        "date": "2026-06-07T18:00:00Z",
                        "recipe": {"title": "Pasta"},
                        "recipeId": "r1",
                        "servings": 2,
                    }
                ],
                "lunch": [
                    {
                        "id": "e2",
                        "date": "2026-06-07T12:00:00Z",
                        "title": "Sandwich",
                        "mealSlot": "lunch",
                    }
                ],
            }
        }
        client = _make_client("get", _make_resp(json_payload=grouped))
        result = await client.async_get_meal_plans()
        assert len(result) == 1
        assert result[0]["id"] == "current"
        assert len(result[0]["slots"]) == 2

    @pytest.mark.asyncio
    async def test_unexpected_type_returns_empty(self):
        client = _make_client("get", _make_resp(json_payload="garbage"))
        assert await client.async_get_meal_plans() == []

    @pytest.mark.asyncio
    async def test_grouped_dict_skips_malformed_entries(self):
        grouped = {
            "2026-06-07": {
                "dinner": ["not-a-dict", {"id": "e1", "date": "2026-06-07T18:00:00Z"}],
                "lunch": "not-a-list",
            },
            "2026-06-08": "not-a-dict",
        }
        client = _make_client("get", _make_resp(json_payload=grouped))
        result = await client.async_get_meal_plans()
        assert len(result[0]["slots"]) == 1


class TestShoppingListNormalisation:
    @pytest.mark.asyncio
    async def test_wraps_items_into_single_list(self):
        items = [{"id": "i1", "name": "Pasta", "checked": False}]
        client = _make_client("get", _make_resp(json_payload=items))
        result = await client.async_get_shopping_lists()
        assert len(result) == 1
        assert result[0]["id"] == "default"
        assert result[0]["items"] == items


class TestPantryNormalisation:
    @pytest.mark.asyncio
    async def test_reads_the_real_response_shape(self):
        """Name and expiry sit elsewhere in the API than the entities expect."""
        row = {
            "id": "stock1",
            "pantryItemId": "item1",
            "quantity": 2,
            "unit": "BOTTLE",
            "expirationDate": "2026-12-30T00:00:00.000Z",
            "pantryItem": {"id": "item1", "name": "Milk"},
        }
        payload = {"data": [row], "pagination": {"hasNextPage": False}}
        client = _make_client("get", _make_resp(json_payload=payload))
        (item,) = await client.async_get_pantry_items()
        assert item["name"] == "Milk"
        assert item["expiresAt"] == "2026-12-30T00:00:00.000Z"
        assert item["pantryItemId"] == "item1"

    @pytest.mark.asyncio
    async def test_reads_every_page(self):
        client = _make_client("get", _make_resp(json_payload={}))
        client._get = AsyncMock(
            side_effect=[
                {"data": [{"id": "a"}], "pagination": {"hasNextPage": True}},
                {"data": [{"id": "b"}], "pagination": {"hasNextPage": False}},
            ]
        )
        assert [i["id"] for i in await client.async_get_pantry_items()] == ["a", "b"]

    @pytest.mark.asyncio
    async def test_unexpected_type_returns_empty(self):
        client = _make_client("get", _make_resp(json_payload="garbage"))
        assert await client.async_get_pantry_items() == []


# ─── Mutation helpers ────────────────────────────────────────────────────────


class TestMutations:
    @pytest.mark.asyncio
    async def test_add_shopping_item_unwraps_array_response(self):
        resp = _make_resp(json_payload=[{"id": "i1", "name": "Bread"}])
        client = _make_client("post", resp)
        result = await client.async_add_shopping_item("list1", "Bread")
        assert result["name"] == "Bread"

    @pytest.mark.asyncio
    async def test_add_shopping_item_includes_quantity_when_set(self):
        resp = _make_resp(json_payload={"id": "i1", "name": "Eggs", "quantity": "12"})
        client = _make_client("post", resp)
        await client.async_add_shopping_item("list1", "Eggs", quantity="12")
        # The .post call payload includes quantity inside items[0].
        post_args = client._session.post.call_args
        assert post_args.kwargs["json"]["items"][0]["quantity"] == "12"

    @pytest.mark.asyncio
    async def test_update_shopping_item_patches_checked(self):
        resp = _make_resp(json_payload={"id": "i1", "checked": True})
        client = _make_client("patch", resp)
        result = await client.async_update_shopping_item("list1", "i1", True)
        assert result["checked"] is True

    @pytest.mark.asyncio
    async def test_remove_shopping_item_deletes(self):
        resp = _make_resp(status=204, json_payload=None)
        client = _make_client("delete", resp)
        # Should not raise
        await client.async_remove_shopping_item("list1", "i1")

    @pytest.mark.asyncio
    async def test_call_voice_tool_posts_with_payload(self):
        resp = _make_resp(json_payload={"speakable": "OK"})
        client = _make_client("post", resp)
        result = await client.async_call_voice_tool(
            "suggest_meal", {"mealSlot": "dinner"}
        )
        assert result["speakable"] == "OK"


# ─── Voice tool executor ─────────────────────────────────────────────────────


class TestExecuteVoiceTool:
    @pytest.mark.asyncio
    async def test_posts_to_voice_execute_with_language(self):
        resp = _make_resp(
            json_payload={"success": True, "data": {}, "speakableResponse": "ok"}
        )
        client = _make_client("post", resp)
        result = await client.async_execute_voice_tool(
            "add_to_shopping_list", {"name": "milk"}, language="nl"
        )
        assert result["speakableResponse"] == "ok"
        call = client._session.post.call_args
        assert call.args[0].endswith("/api/voice/execute")
        assert call.kwargs["json"] == {
            "toolName": "add_to_shopping_list",
            "params": {"name": "milk"},
            "source": "home_assistant",
            "language": "nl",
        }

    @pytest.mark.asyncio
    async def test_language_omitted_when_not_given(self):
        client = _make_client("post", _make_resp(json_payload={"success": True}))
        await client.async_execute_voice_tool("whats_for_dinner", {})
        assert "language" not in client._session.post.call_args.kwargs["json"]

    @pytest.mark.asyncio
    async def test_ha_assist_endpoint_still_used_for_cloud_ai(self):
        """suggest_meal / fill_shopping_list keep going to /voice/ha-assist."""
        client = _make_client("post", _make_resp(json_payload={"speakable": "OK"}))
        await client.async_call_voice_tool("suggest_meal", {})
        call = client._session.post.call_args
        assert call.args[0].endswith("/api/voice/ha-assist")
        assert call.kwargs["json"] == {"tool": "suggest_meal", "params": {}}


# ─── Pantry add (voice tool executor) ────────────────────────────────────────


class TestAddPantryItem:
    @pytest.mark.asyncio
    async def test_posts_add_to_pantry_voice_tool(self):
        """Full payload goes to POST /api/voice/execute as the add_to_pantry tool."""
        resp = _make_resp(
            json_payload={
                "success": True,
                "data": {
                    "name": "milk",
                    "quantity": 2,
                    "unit": "l",
                    "location": "fridge",
                },
                "speakableResponse": "Added milk to your pantry.",
            }
        )
        client = _make_client("post", resp)
        result = await client.async_add_pantry_item(
            "milk",
            quantity=2,
            unit="l",
            location="fridge",
            expiration_days=7,
            language="en",
        )
        assert result["success"] is True
        call = client._session.post.call_args
        assert call.args[0].endswith("/api/voice/execute")
        assert call.kwargs["json"] == {
            "toolName": "add_to_pantry",
            "params": {
                "name": "milk",
                "quantity": 2,
                "unit": "l",
                "location": "fridge",
                "expirationDays": 7,
            },
            "source": "home_assistant",
            "language": "en",
        }

    @pytest.mark.asyncio
    async def test_forwards_timezone_for_calendar_date_maths(self):
        """``timezone`` is sent so "expires in N days" is counted from HA's local today.

        Without it the backend falls back to the profile timezone, then UTC —
        and an 08:00 AEST add with ``expiration_days=3`` landed a day early
        because 08:00 AEST is still the previous calendar day in UTC.
        """
        resp = _make_resp(json_payload={"success": True, "data": {}})
        client = _make_client("post", resp)
        await client.async_add_pantry_item(
            "milk", expiration_days=3, timezone="Australia/Sydney"
        )
        body = client._session.post.call_args.kwargs["json"]
        assert body["timezone"] == "Australia/Sydney"
        assert body["params"] == {"name": "milk", "expirationDays": 3}

    @pytest.mark.asyncio
    async def test_omits_unset_optional_params(self):
        """Only the name is sent when nothing else is given (backend defaults apply)."""
        resp = _make_resp(json_payload={"success": True, "data": {}})
        client = _make_client("post", resp)
        await client.async_add_pantry_item("bread")
        body = client._session.post.call_args.kwargs["json"]
        assert body["params"] == {"name": "bread"}
        assert "language" not in body

    @pytest.mark.asyncio
    async def test_401_raises_auth_failed(self):
        client = _make_client("post", _make_resp(status=401))
        with pytest.raises(ConfigEntryAuthFailed):
            await client.async_add_pantry_item("milk")


# ─── Token provider refresh (long-lived entries don't 401 after TTL) ─────────


class TestTokenProvider:
    @pytest.mark.asyncio
    async def test_request_refreshes_token_via_provider(self):
        """Each request resolves the bearer through the async provider, so a
        token that aged past its TTL is refreshed instead of 401-ing."""
        provider = AsyncMock(return_value="tok_refreshed")
        resp = _make_resp(json_payload={"id": "u1"})
        session = MagicMock(spec=ClientSession)
        session.get = MagicMock(return_value=resp)
        client = CuliplanApiClient(
            session=session, access_token="tok_stale", token_provider=provider
        )

        await client.async_get_user()

        provider.assert_awaited_once()
        sent = session.get.call_args.kwargs["headers"]["Authorization"]
        assert sent == "Bearer tok_refreshed"

    @pytest.mark.asyncio
    async def test_async_get_access_token_returns_provider_value(self):
        provider = AsyncMock(return_value="tok_new")
        client = CuliplanApiClient(
            session=MagicMock(spec=ClientSession),
            access_token="tok_old",
            token_provider=provider,
        )
        assert await client.async_get_access_token() == "tok_new"

    @pytest.mark.asyncio
    async def test_static_token_used_when_no_provider(self):
        """Backward-compat: without a provider the captured token is used."""
        client = CuliplanApiClient(
            session=MagicMock(spec=ClientSession), access_token="tok_static"
        )
        assert await client.async_get_access_token() == "tok_static"
        assert client._headers()["Authorization"] == "Bearer tok_static"


async def test_a_wrong_answer_is_not_a_shopping_list():
    client = CuliplanApiClient(MagicMock(), "t")
    with patch.object(client, "_get", AsyncMock(return_value={"error": "busy"})):
        with pytest.raises(ValueError):
            await client.async_get_shopping_lists()
