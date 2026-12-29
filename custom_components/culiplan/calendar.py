"""Calendar entity — one per Culiplan meal plan (task-1366)."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any, cast

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import CuliplanCoordinator
from .helpers import _build_device_info, parse_day

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Culiplan calendar entities."""
    coordinator: CuliplanCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    # Always create the meal-plan calendar, even for a brand-new account with
    # nothing planned yet: an empty calendar reads as "off", which is clear,
    # while a missing entity looks broken. The API client already emits the
    # "current" plan for the backend's grouped response; this covers the
    # bare-list / unexpected-payload paths that can come back empty.
    meal_plans = (coordinator.data or {}).get("meal_plans") or [
        {"id": "current", "name": "Meal Plan", "slots": []}
    ]
    async_add_entities(
        CuliplanCalendar(coordinator, plan, entry) for plan in meal_plans
    )


class CuliplanCalendar(CoordinatorEntity[CuliplanCoordinator], CalendarEntity):
    """Calendar entity for a single Culiplan meal plan."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: CuliplanCoordinator,
        plan: dict[str, Any],
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._plan = plan
        self._plan_id: str = plan["id"]
        self._attr_unique_id = f"{entry.entry_id}_calendar_{self._plan_id}"
        self._attr_name = plan.get("name", "Meal Plan")
        self._attr_device_info = _build_device_info(entry)

    @property
    def event(self) -> CalendarEvent | None:
        """Return the current/next upcoming event."""
        # All-day events: today's meal stays current until local midnight.
        today = dt_util.now().date()
        upcoming = [e for e in self._build_events() if e.end > today]
        return upcoming[0] if upcoming else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose recipe metadata for the current/next event (IDs only, §14.3)."""
        ev = self.event
        if ev is None or ev.description is None:
            return {}
        try:
            return cast(dict[str, Any], json.loads(ev.description))
        except (ValueError, TypeError):
            return {}

    async def async_get_events(
        self,
        hass: HomeAssistant,
        start_date: datetime,
        end_date: datetime,
    ) -> list[CalendarEvent]:
        """Return events within the requested window."""
        return [
            e
            for e in self._build_events()
            if e.start_datetime_local < end_date and e.end_datetime_local > start_date
        ]

    def _build_events(self) -> list[CalendarEvent]:
        """Convert meal plan slots into CalendarEvent objects."""
        events: list[CalendarEvent] = []
        for plan in (self.coordinator.data or {}).get("meal_plans", []):
            if plan["id"] != self._plan_id:
                continue
            for slot in plan.get("slots", []):
                try:
                    # A meal is planned for a day, not a time.
                    start = parse_day(slot["date"])
                    end = start + timedelta(days=1)
                    # Recipe metadata goes into description as JSON (IDs only per §14.3).
                    description = json.dumps(
                        {
                            "recipe_id": slot.get("recipeId"),
                            "servings": slot.get("servings"),
                            "course": slot.get("course"),
                        }
                    )
                    events.append(
                        CalendarEvent(
                            start=start,
                            end=end,
                            summary=slot.get("title", "Meal"),
                            description=description,
                            uid=slot.get("id"),
                        )
                    )
                except (KeyError, ValueError) as err:
                    _LOGGER.debug("Skipping malformed meal slot: %s", err)
        return sorted(events, key=lambda e: e.start)

    def _handle_coordinator_update(self) -> None:
        plans = (self.coordinator.data or {}).get("meal_plans", [])
        for plan in plans:
            if plan["id"] == self._plan_id:
                self._plan = plan
                break
        super()._handle_coordinator_update()
