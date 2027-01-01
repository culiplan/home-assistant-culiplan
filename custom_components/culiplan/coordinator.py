"""WebSocket-backed DataUpdateCoordinator for the Culiplan integration."""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import timedelta
from typing import Any

import socketio

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .ai.types import PremiumRequiredError
from .api import CuliplanApiClient
from .const import BASE_URL, DOMAIN

_LOGGER = logging.getLogger(__name__)

HA_NAMESPACE = "/ha-events"
HA_EVENT = "ha:event"
HA_ERROR = "ha:error"

# Everything is read again this often: what Culiplan does not push (pantry
# changes) shows up, a failed read is repeated, and a long outage is noticed.
REFRESH_INTERVAL = timedelta(minutes=15)
_CONNECT_TIMEOUT = 30
_RECONNECT_INITIAL_DELAY = 2.0
_RECONNECT_MAX_DELAY = 120.0
_RECONNECT_FACTOR = 2.0


class CuliplanCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Push-first coordinator backed by the /ha-events Socket.IO namespace."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: CuliplanApiClient,
        entry: ConfigEntry,
    ) -> None:
        # HA 2025.5+ added `config_entry` as a keyword arg to
        # DataUpdateCoordinator.__init__ and made it required in 2026.x.
        # Older HA versions (2024.10, our CI floor) reject the kwarg with a
        # TypeError, so fall back to the legacy signature on those.
        try:
            super().__init__(
                hass,
                _LOGGER,
                name=DOMAIN,
                update_interval=REFRESH_INTERVAL,
                config_entry=entry,  # type: ignore[call-arg]
            )
        except TypeError:
            super().__init__(
                hass, _LOGGER, name=DOMAIN, update_interval=REFRESH_INTERVAL
            )
        self.client = client
        self.entry = entry
        self._sio: socketio.AsyncClient | None = None
        self._reconnect_task: asyncio.Task[None] | None = None
        self._connected = False
        self._stopped = (
            False  # set by async_stop(); guards against post-unload reconnects
        )
        # Culiplan refused the sign-in. Nothing works until the user signs in
        # again, which reloads the entry and creates a new coordinator.
        self.signed_out = False

    # ─── Lifecycle ────────────────────────────────────────────────────────────

    async def async_start(self) -> None:
        """Connect to Socket.IO."""
        self._stopped = False
        await self._connect()

    async def async_stop(self) -> None:
        """Disconnect Socket.IO and cancel background tasks."""
        self._stopped = True
        if self._reconnect_task and not self._reconnect_task.done():
            self._reconnect_task.cancel()
            try:
                await self._reconnect_task
            except asyncio.CancelledError:
                pass
            self._reconnect_task = None
        if self._sio:
            try:
                await self._sio.disconnect()
            except Exception:  # noqa: BLE001
                pass
            self._sio = None

    # ─── DataUpdateCoordinator protocol ─────────────────────────────────────

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch full state from REST; called on start and after reconnect.

        Core endpoints (meal plans, shopping list) failing aborts setup so HA
        retries. Premium-gated endpoints (pantry, energy) returning 403 just
        omit their slice — sensors fall back to ``unavailable``.
        """
        if self.signed_out:  # this read was planned before the sign-in was refused
            raise UpdateFailed("Sign in to Culiplan again")
        try:
            meal_plans = await self.client.async_get_meal_plans()
            shopping_lists = await self.client.async_get_shopping_lists()
        except ConfigEntryAuthFailed:
            raise
        except Exception as err:
            raise UpdateFailed(f"Culiplan REST fetch failed: {err}") from err

        # One slice that fails keeps its last value.
        last = self.data or {}
        pantry_items: list[dict[str, Any]] = last.get("pantry_items", [])
        try:
            pantry_items = await self.client.async_get_pantry_items()
        except PremiumRequiredError:
            _LOGGER.debug("Pantry not available on current plan; skipping")
        except ConfigEntryAuthFailed:
            raise
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Pantry fetch failed (continuing): %s", err)

        energy_today: dict[str, Any] | None = last.get("energy_today")
        try:
            energy_today = await self.client.async_get_energy_today()
        except PremiumRequiredError:
            _LOGGER.debug("Energy data not available on current plan; skipping")
        except ConfigEntryAuthFailed:
            raise
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Energy fetch failed (continuing): %s", err)

        if self._sio is not None and not (self._connected and self._sio.connected):
            self._connected = False
            self._schedule_reconnect()

        return {
            **last,
            "meal_plans": meal_plans,
            "shopping_lists": shopping_lists,
            "pantry_items": pantry_items,
            "energy_today": energy_today,
        }

    # ─── Socket.IO connection ─────────────────────────────────────────────────

    async def _connect(self) -> None:
        """Create the Socket.IO client and connect to the HA namespace."""
        if self._stopped:
            return

        access_token = await self._get_valid_token()

        sio = socketio.AsyncClient(
            reconnection=False,
            logger=False,
            engineio_logger=False,
        )
        self._sio = sio

        # python-socketio's @AsyncClient.event / .on decorators are untyped in
        # the installed stubs (the library ships no py.typed). Per-line ignore
        # keeps the strict-mode check on for the rest of this module while
        # acknowledging the upstream gap explicitly.
        @sio.event(namespace=HA_NAMESPACE)  # type: ignore[untyped-decorator]
        async def connect() -> None:
            _LOGGER.info("Connected to Culiplan /ha-events")
            self._connected = True
            # Not awaited: a connection lost while this handler still runs is
            # never reported.
            self.hass.async_create_background_task(
                self.async_request_refresh(), name=f"{DOMAIN}_refresh"
            )

        @sio.event(namespace=HA_NAMESPACE)  # type: ignore[untyped-decorator]
        async def disconnect(reason: str | None = None) -> None:
            _LOGGER.warning("Disconnected from Culiplan /ha-events: %s", reason)
            self._connected = False
            self._schedule_reconnect()

        @sio.on(HA_EVENT, namespace=HA_NAMESPACE)  # type: ignore[untyped-decorator]
        async def on_ha_event(payload: dict[str, Any]) -> None:
            await self._handle_event(payload)

        @sio.on(HA_ERROR, namespace=HA_NAMESPACE)  # type: ignore[untyped-decorator]
        async def on_ha_error(payload: dict[str, Any]) -> None:
            _LOGGER.warning("HA gateway error: %s", payload.get("message"))

        try:
            async with asyncio.timeout(_CONNECT_TIMEOUT):
                await sio.connect(
                    BASE_URL,
                    namespaces=[HA_NAMESPACE],
                    auth={"token": access_token},
                    transports=["websocket"],
                    wait_timeout=15,
                )
        except (socketio.exceptions.ConnectionError, TimeoutError) as err:
            _LOGGER.warning("Could not connect to /ha-events: %r", err)
            self._connected = False
            self._schedule_reconnect()

    async def _handle_event(self, payload: dict[str, Any]) -> None:
        event_type: str = payload.get("type", "")
        _LOGGER.debug("ha:event type=%s id=%s", event_type, payload.get("id"))

        if event_type == "meal_plan.updated":
            await self._refresh_meal_plans()
            # Energy estimate depends on today's meal plans — refresh together.
            await self._refresh_energy()
        elif event_type.startswith("shopping_list.item."):
            await self._refresh_shopping_lists()
        elif event_type.startswith("pantry.item."):
            await self._refresh_pantry()
        elif event_type == "dinner_party.updated":
            # task-1380 AC#3 — live update; trigger coordinator listeners so
            # DinnerPartyActiveBinarySensor.async_update() is scheduled.
            self.async_set_updated_data(self.data or {})
        elif event_type in (
            "cooking.session.updated",
            "cooking.session.started",
            "cooking.session.completed",
        ):
            # task-1397 — re-fetch active session and sync HA timer entities.
            # ID-only payload (§14.3); the full session is re-fetched here.
            await self._refresh_cooking_session()

    async def _async_merge(self, part: dict[str, Any]) -> None:
        """Show a part that was read again.

        After a failed read the other parts are old, so then everything is read.
        """
        if not self.last_update_success:
            await self.async_request_refresh()
            return
        # Not async_set_updated_data: it would put off the next full read.
        self.data = {**(self.data or {}), **part}
        self.async_update_listeners()

    async def _refresh_meal_plans(self) -> None:
        try:
            meal_plans = await self.client.async_get_meal_plans()
            await self._async_merge({"meal_plans": meal_plans})
        except ConfigEntryAuthFailed as err:
            self.async_set_signed_out(err)
        except Exception as err:
            _LOGGER.error("Failed to refresh meal plans: %s", err)

    async def _refresh_shopping_lists(self) -> None:
        try:
            shopping_lists = await self.client.async_get_shopping_lists()
            await self._async_merge({"shopping_lists": shopping_lists})
        except ConfigEntryAuthFailed as err:
            self.async_set_signed_out(err)
        except Exception as err:
            _LOGGER.error("Failed to refresh shopping lists: %s", err)

    async def _refresh_pantry(self) -> None:
        try:
            pantry_items = await self.client.async_get_pantry_items()
            await self._async_merge({"pantry_items": pantry_items})
        except ConfigEntryAuthFailed as err:
            self.async_set_signed_out(err)
        except Exception as err:
            _LOGGER.error("Failed to refresh pantry items: %s", err)

    async def _refresh_cooking_session(self) -> None:
        """Re-fetch the active cooking session and sync HA timer entities.

        Called when the coordinator receives a cooking.session.* event.
        Timer sync is a best-effort operation; failures are logged, not raised.
        """
        try:
            # Import here to avoid circular imports between coordinator and
            # cooking_services (cooking_services imports from api, not coordinator).
            from .cooking_services import sync_ha_timers  # noqa: PLC0415

            sessions = await self.client.async_get(
                "/api/cooking-sessions?status=active&limit=1"
            )
            items: list[Any]
            if isinstance(sessions, list):
                items = sessions
            elif isinstance(sessions, dict):
                items = sessions.get("sessions", sessions.get("data", [])) or []
            else:
                items = []

            if items:
                session = items[0]
                await sync_ha_timers(self.hass, session)
                # Update coordinator data so Lovelace card can refresh.
                await self._async_merge({"active_cooking_session": session})
            else:
                # Session ended — clear from coordinator data.
                await self._async_merge({"active_cooking_session": None})
        except ConfigEntryAuthFailed as err:
            self.async_set_signed_out(err)
        except Exception as err:
            _LOGGER.error("Failed to refresh cooking session: %s", err)

    async def _refresh_energy(self) -> None:
        """Re-fetch today's kWh estimate (task-1399). Called after meal_plan.updated."""
        try:
            energy_today = await self.client.async_get_energy_today()
            await self._async_merge({"energy_today": energy_today})
        except ConfigEntryAuthFailed as err:
            self.async_set_signed_out(err)
        except Exception as err:
            _LOGGER.error("Failed to refresh energy today: %s", err)

    # ─── Reconnect logic ─────────────────────────────────────────────────────

    def _schedule_reconnect(self, delay: float = _RECONNECT_INITIAL_DELAY) -> None:
        """Schedule reconnect with exponential backoff.

        No-op when stopped, or when the user has to sign in again first.
        """
        if self._stopped or self.signed_out:
            return
        if self._reconnect_task and not self._reconnect_task.done():
            return

        async def _reconnect_loop(initial_delay: float) -> None:
            wait = initial_delay
            while not (self._connected or self._stopped or self.signed_out):
                _LOGGER.info("Reconnecting to Culiplan in %.0f s…", wait)
                # Spread: after an outage all homes reconnect at once.
                await asyncio.sleep(wait * random.uniform(0.5, 1.5))
                if self._stopped:
                    return
                try:
                    if self._sio:
                        await self._sio.disconnect()
                    await self._connect()
                    if self._connected:
                        return
                except ConfigEntryAuthFailed as err:
                    self.async_set_signed_out(err)
                    return
                except Exception as err:
                    _LOGGER.warning("Reconnect attempt failed: %s", err)
                wait = min(wait * _RECONNECT_FACTOR, _RECONNECT_MAX_DELAY)

        # Use HA-managed background task so HA can cancel it on shutdown.
        self._reconnect_task = self.hass.async_create_background_task(
            _reconnect_loop(delay),
            name=f"{DOMAIN}_reconnect",
        )

    # ─── Signed out ──────────────────────────────────────────────────────────

    def async_set_signed_out(self, err: ConfigEntryAuthFailed) -> None:
        """Ask the user to sign in again and stop trying with the refused key.

        Home Assistant only turns ConfigEntryAuthFailed into its "sign in
        again" notice during setup and full refreshes. Errors from the
        reconnect loop and the partial refreshes have to report it themselves;
        they used to log it and keep retrying forever.
        """
        if self.signed_out or self._stopped:
            return
        self.signed_out = True
        self.update_interval = None
        _LOGGER.warning(
            "Culiplan refused the sign-in; sign in again to reconnect: %s", err
        )
        self.last_update_success = False
        self.async_update_listeners()
        self.entry.async_start_reauth(self.hass)

    # ─── Token helpers ───────────────────────────────────────────────────────

    async def _get_valid_token(self) -> str:
        """Return a currently-valid access token for the Socket.IO handshake.

        Delegates to the REST client's shared token provider so a single
        OAuth2Session owns refresh — two sessions refreshing the same entry
        would race the single-use refresh-token rotation.
        """
        return await self.client.async_get_access_token()
