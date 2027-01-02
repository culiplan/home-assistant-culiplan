"""Counts down the timers of the recipe somebody is cooking.

Home Assistant cannot start a timer that the user did not make beforehand, so
the integration keeps the time itself. When a timer is done there is a
notification, and the event ``culiplan_recipe_timer_finished`` for automations.
"""

from __future__ import annotations

from datetime import datetime
import logging
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.core import CALLBACK_TYPE, HassJob, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.translation import async_get_translations

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

EVENT_TIMER_FINISHED = f"{DOMAIN}_recipe_timer_finished"


class RecipeTimers:
    """The running timers of one account."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._running: dict[str, CALLBACK_TYPE] = {}
        self._rung: set[str] = set()

    @callback  # type: ignore[untyped-decorator]
    def async_sync(self, session: dict[str, Any] | None) -> None:
        """Follow the timers of this session; without a session, stop them all.

        Setting a timer again gives it a new id, so a known id keeps running.
        """
        session = session or {}
        timers = {t["id"]: t for t in session.get("timers") or [] if t.get("id")}
        for timer_id in self._running.keys() - timers.keys():
            self._running.pop(timer_id)()
        self._rung &= timers.keys()
        for timer_id, timer in timers.items():
            left = int(timer.get("remainingSec") or 0)
            if left <= 0 or timer_id in self._running or timer_id in self._rung:
                continue
            self._start(session.get("id"), timer, left)

    @callback  # type: ignore[untyped-decorator]
    def async_stop(self) -> None:
        """Stop counting. Culiplan keeps the timers, so they can be picked up again."""
        self.async_sync(None)

    def _start(self, session_id: str | None, timer: dict[str, Any], left: int) -> None:
        timer_id = timer["id"]

        async def _done(_now: datetime) -> None:
            self._running.pop(timer_id, None)
            self._rung.add(timer_id)
            label = timer.get("label") or ""
            self._hass.bus.async_fire(
                EVENT_TIMER_FINISHED,
                {
                    "session_id": session_id,
                    "label": label,
                    "duration_sec": timer.get("durationSec"),
                },
            )
            key = f"component.{DOMAIN}.exceptions.recipe_timer_finished.message"
            texts = await async_get_translations(
                self._hass, self._hass.config.language, "exceptions", {DOMAIN}
            )
            persistent_notification.async_create(
                self._hass,
                texts.get(key, "{label}").replace("{label}", label),
                title="Culiplan",
                notification_id=f"{DOMAIN}_timer_{timer_id}",
            )

        self._running[timer_id] = async_call_later(
            self._hass, left, HassJob(_done, cancel_on_shutdown=True)
        )
        _LOGGER.debug("Recipe timer %s rings in %d s", timer_id, left)
