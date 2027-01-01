"""Tests for the native HA update entity (custom_components/culiplan/update.py).

The entity is Vincent's primary install/update path (no HACS on his HAOS),
so its install / auto-install / release-notes behaviour gets covered here.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.util import dt as dt_util

from custom_components.culiplan.update import (
    CuliplanUpdateEntity,
    _installed_version,
    async_setup_entry,
)
from custom_components.culiplan.updater import LatestRelease


# ─── _installed_version ───────────────────────────────────────────────────────


def test_installed_version_reads_manifest():
    """_installed_version reads the version from the integration manifest."""
    version = _installed_version()
    # Always a SemVer-ish string; never the "0.0.0" fallback in a real repo.
    assert version != "0.0.0"
    assert "." in version


def test_installed_version_fallback_on_manifest_failure():
    """Returns "0.0.0" when the cached manifest version is unavailable.

    The manifest is read once in const.py (at import, off the event loop) and
    yields "dev" if unreadable; update.py maps that to the "0.0.0" sentinel.
    """
    with patch("custom_components.culiplan.update.MANIFEST_VERSION", "dev"):
        assert _installed_version() == "0.0.0"


# ─── CuliplanUpdateEntity ─────────────────────────────────────────────────────


def _make_entry(options: dict | None = None):
    entry = MagicMock()
    entry.entry_id = "entry_test"
    entry.data = {}
    entry.options = options or {}
    entry.disabled_by = None
    return entry


def _entity(options: dict | None = None, others: list | None = None):
    entry = _make_entry(options)
    ent = CuliplanUpdateEntity(entry)
    ent.hass = MagicMock()
    ent.hass.config_entries.async_entries.return_value = [entry, *(others or [])]
    ent.async_write_ha_state = MagicMock()
    return ent


def _make_release(version: str = "9.9.9", notes: str | None = "release notes"):
    return LatestRelease(
        version=version,
        zipball_url=f"https://example.test/v{version}.zip",
        html_url=f"https://example.test/releases/v{version}",
        notes=notes,
    )


class TestEntityConstruction:
    def test_unique_id_is_per_entry(self):
        entry = _make_entry()
        ent = CuliplanUpdateEntity(entry)
        assert ent.unique_id == "entry_test_update"

    def test_installed_version_set(self):
        ent = CuliplanUpdateEntity(_make_entry())
        assert ent.installed_version is not None
        assert ent.latest_version == ent.installed_version  # before first poll


class TestAutoUpdatePreference:
    def test_default_is_on(self):
        assert _entity()._auto_update_enabled() is True

    def test_options_override_to_off(self):
        assert _entity(options={"auto_update": False})._auto_update_enabled() is False

    def test_off_for_one_account_is_off_for_all(self):
        """They share the files. An account that is switched off has no say."""
        other = _make_entry(options={"auto_update": False})
        assert _entity(others=[other])._auto_update_enabled() is False
        other.disabled_by = "user"
        assert _entity(others=[other])._auto_update_enabled() is True


class TestAsyncUpdate:
    @pytest.mark.asyncio
    async def test_no_release_keeps_state(self):
        ent = CuliplanUpdateEntity(_make_entry())
        with patch(
            "custom_components.culiplan.update.async_check_latest",
            new=AsyncMock(return_value=None),
        ):
            await ent.async_update()
        # Without a release we report no update
        assert ent.latest_version == ent.installed_version

    @pytest.mark.asyncio
    async def test_newer_release_updates_attrs(self):
        ent = _entity(options={"auto_update": False})
        ent._attr_installed_version = "0.0.1"
        release = _make_release("9.9.9")
        with patch(
            "custom_components.culiplan.update.async_check_latest",
            new=AsyncMock(return_value=release),
        ):
            await ent.async_update()
        assert ent.latest_version == "9.9.9"
        assert ent._attr_release_url == release.html_url

    @pytest.mark.asyncio
    async def test_auto_install_when_enabled(self):
        ent = _entity(options={"auto_update": True})
        ent._attr_installed_version = "0.0.1"
        release = _make_release("9.9.9")

        with (
            patch(
                "custom_components.culiplan.update.async_check_latest",
                new=AsyncMock(return_value=release),
            ),
            patch(
                "custom_components.culiplan.update.async_perform_update",
                new=AsyncMock(),
            ) as perform,
        ):
            await ent.async_update()

        perform.assert_awaited_once()
        # Loop-guard set so a second poll for the same version is a no-op.
        assert ent._auto_installed_version == "9.9.9"

    @pytest.mark.asyncio
    async def test_auto_install_skipped_when_already_installed_this_release(self):
        ent = _entity(options={"auto_update": True})
        ent._attr_installed_version = "0.0.1"
        ent._auto_installed_version = "9.9.9"
        release = _make_release("9.9.9")

        with (
            patch(
                "custom_components.culiplan.update.async_check_latest",
                new=AsyncMock(return_value=release),
            ),
            patch(
                "custom_components.culiplan.update.async_perform_update",
                new=AsyncMock(),
            ) as perform,
        ):
            await ent.async_update()

        perform.assert_not_awaited()


class TestReleaseNotes:
    @pytest.mark.asyncio
    async def test_returns_notes_when_release_cached(self):
        ent = CuliplanUpdateEntity(_make_entry())
        ent._latest_release = _make_release("9.9.9", notes="line 1\nline 2")
        notes = await ent.async_release_notes()
        assert notes == "line 1\nline 2"

    @pytest.mark.asyncio
    async def test_returns_none_when_no_release(self):
        ent = CuliplanUpdateEntity(_make_entry())
        ent._latest_release = None
        assert await ent.async_release_notes() is None

    @pytest.mark.asyncio
    async def test_returns_none_when_release_has_no_notes(self):
        ent = CuliplanUpdateEntity(_make_entry())
        ent._latest_release = _make_release("9.9.9", notes=None)
        assert await ent.async_release_notes() is None


async def test_homes_install_spread_over_a_day():
    """A bad release can be withdrawn before everybody has it."""
    now = dt_util.utcnow()

    def turns(hours):
        release = _make_release()
        release.published_at = now - timedelta(hours=hours)
        found = []
        for number in range(100):
            ent = _entity()
            ent._entry.entry_id = f"home{number}"
            found.append(ent._is_our_turn(release))
        return sum(found)

    assert turns(0) < 5 < 35 < turns(12) < 65
    assert turns(24) == 100


class TestAsyncInstall:
    @pytest.fixture(autouse=True)
    def ask(self):
        with patch("custom_components.culiplan.update.async_ask_restart") as ask:
            yield ask

    @pytest.mark.asyncio
    async def test_install_asks_for_a_restart(self, ask):
        ent = _entity()
        ent._latest_release = _make_release("9.9.9")

        with patch(
            "custom_components.culiplan.update.async_perform_update",
            new=AsyncMock(),
        ) as perform:
            await ent.async_install(version=None, backup=False)
        perform.assert_awaited_once()
        ent.hass.services.async_call.assert_not_called()
        ask.assert_called_once_with(ent.hass, "9.9.9")
        assert ent._attr_installed_version == "9.9.9"

    @pytest.mark.asyncio
    async def test_install_falls_back_to_fresh_check(self):
        ent = _entity()

        release = _make_release("9.9.9")
        with (
            patch(
                "custom_components.culiplan.update.async_check_latest",
                new=AsyncMock(return_value=release),
            ),
            patch(
                "custom_components.culiplan.update.async_perform_update",
                new=AsyncMock(),
            ) as perform,
        ):
            await ent.async_install(version=None, backup=False)
        perform.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_install_raises_when_github_unreachable(self):
        from homeassistant.exceptions import HomeAssistantError

        ent = _entity()
        with patch(
            "custom_components.culiplan.update.async_check_latest",
            new=AsyncMock(return_value=None),
        ):
            with pytest.raises(HomeAssistantError):
                await ent.async_install(version=None, backup=False)

    @pytest.mark.asyncio
    async def test_install_clears_in_progress_on_failure(self):
        from homeassistant.exceptions import HomeAssistantError

        ent = _entity()
        ent._latest_release = _make_release("9.9.9")

        with patch(
            "custom_components.culiplan.update.async_perform_update",
            new=AsyncMock(side_effect=RuntimeError("zip-slip blocked")),
        ):
            with pytest.raises(HomeAssistantError):
                await ent.async_install(version=None, backup=False)
        assert ent._attr_in_progress is False


# ─── async_setup_entry / async_added_to_hass ─────────────────────────────────


class TestSetup:
    @pytest.mark.asyncio
    async def test_async_setup_entry_adds_one_entity(self):
        hass = MagicMock()
        entry = _make_entry()
        async_add_entities = MagicMock()
        await async_setup_entry(hass, entry, async_add_entities)
        async_add_entities.assert_called_once()
        added = async_add_entities.call_args[0][0]
        assert len(added) == 1
        assert isinstance(added[0], CuliplanUpdateEntity)

    @pytest.mark.asyncio
    async def test_async_added_to_hass_polls_immediately(self):
        ent = _entity()
        ent.async_write_ha_state = MagicMock()
        with patch.object(ent, "async_update", new=AsyncMock()) as update:
            await ent.async_added_to_hass()
        update.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_async_added_to_hass_swallows_network_error(self):
        """Startup must NEVER fail because GitHub is unreachable."""
        ent = _entity()
        with patch.object(
            ent, "async_update", new=AsyncMock(side_effect=Exception("net"))
        ):
            # Should not raise
            await ent.async_added_to_hass()
