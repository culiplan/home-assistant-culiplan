"""Update platform — native HA update entity backed by the GitHub self-updater.

Exposes a single ``update.culiplan_update`` entity so the integration's own
updates surface the standard Home Assistant way: an "Update available — Install"
card on the device page AND in Settings → Updates, with release notes. No HACS
required. ``Install`` reuses :func:`updater.async_perform_update` and then asks for
a restart in Settings (see :func:`repairs.async_ask_restart`). The entity polls
GitHub for the latest release on ``SCAN_INTERVAL`` (and whenever HA refreshes it on demand).

v0.9.0 additions
----------------
* Polls every 1 hour instead of 6 (faster detection of new releases).
* Performs an immediate GitHub check on HA restart via ``async_added_to_hass``
  so the entity never shows "up-to-date" on startup when a newer release exists.
* Reads the ``auto_update`` preference from config-entry options (persisted via
  the Options flow). When enabled (default) the entity auto-installs each new
  version exactly once per version string.

v0.12.0 change
--------------
* The HA UpdateEntity ``auto_update`` property is **no longer overridden** here.
  Previously we returned the persisted preference, which surfaced an
  ``auto_update`` switch in the entity's more-info dialog — but that switch is
  read-only at the framework level, so taps appeared to do nothing and then
  reverted. Auto-update behavior is unchanged (silent install on next poll if
  the persisted preference is on, default on); the persistent on/off control
  is the Options-flow checkbox at Settings → Devices & Services → Culiplan →
  Configure → "Update Culiplan automatically".

v0.16.9 changes
---------------
* Home Assistant is never restarted by an update, it only asks for it.
* Homes install a new release at their own moment within a day, so a bad one can
  be withdrawn before everybody has it.
* Turning automatic updates off on one linked account turns them off: the files
  are shared by all of them.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import timedelta
from typing import Any

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN, MANIFEST_VERSION
from .helpers import _build_device_info
from .repairs import async_ask_restart
from .updater import LatestRelease, async_check_latest, async_perform_update, is_newer

_LOGGER = logging.getLogger(__name__)

# How often HA polls GitHub for a newer release (also refreshable on demand).
SCAN_INTERVAL = timedelta(hours=1)

# Automatic installs are spread over this time after a release.
_SPREAD = timedelta(hours=24)


def _installed_version() -> str:
    """Return the running integration version.

    Sourced from ``const.MANIFEST_VERSION`` (read once at module import).
    Reading manifest.json here instead blocked the event loop, since this is
    called from entity construction during platform setup.
    """
    return "0.0.0" if MANIFEST_VERSION == "dev" else MANIFEST_VERSION


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Culiplan self-update entity."""
    async_add_entities([CuliplanUpdateEntity(entry)])


class CuliplanUpdateEntity(UpdateEntity):
    """Reports installed vs latest GitHub release and self-installs on demand."""

    _attr_has_entity_name = True
    _attr_name = "Update"
    _attr_title = "Culiplan"
    _attr_supported_features = (
        UpdateEntityFeature.INSTALL | UpdateEntityFeature.RELEASE_NOTES
    )

    def __init__(self, entry: ConfigEntry) -> None:
        """Initialise from the config entry (device grouping + version).

        Per-entry unique_id (v0.13.0) — pre-v0.13.0 entries used the legacy
        ``f"{DOMAIN}_update"`` form; ``__init__.async_migrate_entry`` rewrites
        those in the entity registry on first load after upgrade.
        """
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_update"
        self._attr_device_info = _build_device_info(entry)
        installed = _installed_version()
        self._attr_installed_version = installed
        # Until the first poll we report "no update" by mirroring installed.
        self._attr_latest_version = installed
        self._latest_release: LatestRelease | None = None
        # Loop-guard: track the latest version for which we already triggered
        # an auto-install so we never fire twice for the same release.
        self._auto_installed_version: str | None = None

    # ------------------------------------------------------------------
    # Auto-update preference (read live from config-entry options)
    # ------------------------------------------------------------------

    def _auto_update_enabled(self) -> bool:
        """Return whether no linked account turned automatic updates off.

        Intentionally NOT exposed as the ``auto_update`` property because the
        HA UpdateEntity framework renders that as a read-only switch — taps
        appear to toggle but revert on the next state write. Users change the
        preference via the Options flow instead. See module docstring (v0.12.0).
        """
        return all(
            entry.options.get("auto_update", True)
            for entry in self.hass.config_entries.async_entries(DOMAIN)
            if entry.disabled_by is None
        )

    def _is_our_turn(self, release: LatestRelease) -> bool:
        """Return whether this home's moment after the release has come."""
        if release.published_at is None:
            return True
        share = (
            int(hashlib.sha256(self._entry.entry_id.encode()).hexdigest(), 16) % 1000
        )
        return dt_util.utcnow() >= release.published_at + _SPREAD * share / 1000

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def async_added_to_hass(self) -> None:
        """Run an immediate GitHub check on startup so we never show a false 'up-to-date'."""
        await super().async_added_to_hass()
        try:
            await self.async_update()
            self.async_write_ha_state()
        except Exception:  # noqa: BLE001
            # Never let a startup network failure break the entity setup.
            pass

    async def async_update(self) -> None:
        """Poll GitHub for the latest release (silent on network failure).

        If auto-update is enabled (Options flow, default on) and a genuinely
        newer version is found that we have not yet auto-installed, trigger
        installation immediately. The ``_auto_installed_version`` guard ensures
        each version fires at most once (across the lifetime of the entity
        object; a restart resets the guard, but by then installed==latest so
        the condition won't re-fire).
        """
        release = await async_check_latest(self.hass)
        if release is None:
            return
        self._latest_release = release
        self._attr_latest_version = release.version
        self._attr_release_url = release.html_url

        installed = self._attr_installed_version or _installed_version()

        if (
            self._auto_update_enabled()
            and is_newer(release.version, installed)
            and not self._attr_in_progress
            and self._auto_installed_version != release.version
            and self._is_our_turn(release)
        ):
            _LOGGER.info(
                "[culiplan][update] Auto-update: installing %s (installed: %s)",
                release.version,
                installed,
            )
            # Mark before the await so a concurrent poll can't double-trigger.
            self._auto_installed_version = release.version
            await self.async_install(None, False)

    async def async_release_notes(self) -> str | None:
        """Return the latest release's notes for the update dialog."""
        if self._latest_release is None:
            return None
        return self._latest_release.notes or None

    async def async_install(
        self, version: str | None, backup: bool, **kwargs: Any
    ) -> None:
        """Put the latest release on disk, then ask for a restart.

        ``version``/``backup`` from the HA framework are ignored: this entity
        always installs the latest release, and a failed install leaves the old
        files in place (see :func:`updater.async_perform_update`).
        """
        release = self._latest_release or await async_check_latest(self.hass)
        if release is None:
            raise HomeAssistantError(
                "Could not reach GitHub to fetch the latest Culiplan release"
            )

        self._attr_in_progress = True
        self.async_write_ha_state()
        try:
            await async_perform_update(self.hass, release)
        except Exception as exc:  # noqa: BLE001
            raise HomeAssistantError(f"Culiplan update failed: {exc}") from exc
        finally:
            self._attr_in_progress = False
            self.async_write_ha_state()

        self._attr_installed_version = release.version
        self.async_write_ha_state()
        async_ask_restart(self.hass, release.version)
