"""Coverage for cooking_services.py helpers + error paths."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from homeassistant.exceptions import HomeAssistantError

from custom_components.culiplan.ai.types import PremiumRequiredError


# ─── _get_active_session ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_get_active_session_other_error_wraps():
    from custom_components.culiplan.cooking_services import _get_active_session

    client = MagicMock()
    client.async_get_cooking_session = AsyncMock(side_effect=RuntimeError("down"))
    with pytest.raises(HomeAssistantError) as excinfo:
        await _get_active_session(client)
    assert (
        getattr(excinfo.value, "translation_key", "") == "cooking_session_fetch_failed"
    )


# ─── _patch_session ──────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_patch_session_success():
    from custom_components.culiplan.cooking_services import _patch_session

    client = MagicMock()
    client._patch = AsyncMock(return_value={"id": "s1", "currentStep": 2})
    result = await _patch_session(client, "s1", {"currentStep": 2})
    assert result["currentStep"] == 2


@pytest.mark.asyncio
async def test_patch_session_premium_required_propagates():
    from custom_components.culiplan.cooking_services import _patch_session

    client = MagicMock()
    client._patch = AsyncMock(
        side_effect=PremiumRequiredError(feature="cooking", upgrade_url="https://x")
    )
    with pytest.raises(PremiumRequiredError):
        await _patch_session(client, "s1", {})


@pytest.mark.asyncio
async def test_patch_session_other_error_wraps():
    from custom_components.culiplan.cooking_services import _patch_session

    client = MagicMock()
    client._patch = AsyncMock(side_effect=RuntimeError("boom"))
    with pytest.raises(HomeAssistantError) as excinfo:
        await _patch_session(client, "s1", {})
    assert (
        getattr(excinfo.value, "translation_key", "") == "cooking_session_update_failed"
    )


# ─── async_unregister_cooking_services ───────────────────────────────────────


def test_async_unregister_cooking_services_removes_each():
    from custom_components.culiplan.cooking_services import (
        COOKING_SERVICES,
        async_unregister_cooking_services,
    )

    hass = MagicMock()
    hass.services.has_service.return_value = True
    hass.services.async_remove = MagicMock()
    async_unregister_cooking_services(hass)
    assert hass.services.async_remove.call_count == len(COOKING_SERVICES)


def test_async_unregister_cooking_services_skips_missing():
    """Already-removed services are skipped."""
    from custom_components.culiplan.cooking_services import (
        async_unregister_cooking_services,
    )

    hass = MagicMock()
    hass.services.has_service.return_value = False
    hass.services.async_remove = MagicMock()
    async_unregister_cooking_services(hass)
    hass.services.async_remove.assert_not_called()
