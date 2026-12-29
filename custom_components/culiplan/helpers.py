"""Shared helpers for the Culiplan integration."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import CONF_HA_USER_ID, DOMAIN, MANIFEST_VERSION


def _build_device_info(entry: ConfigEntry) -> DeviceInfo:
    """Return a canonical DeviceInfo for all Culiplan entities.

    ``sw_version`` comes from ``const.MANIFEST_VERSION``, which is read once at
    module import. This used to read manifest.json on every call — but the
    function runs inside platform setup on the event loop, so HA flagged it as
    a blocking call on every startup.
    """
    sw_version: str | None = None if MANIFEST_VERSION == "dev" else MANIFEST_VERSION

    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="Culiplan",
        manufacturer="Culiplan",
        model="Meal Planner",
        sw_version=sw_version,
        configuration_url="https://culiplan.com",
        entry_type=DeviceEntryType.SERVICE,
    )


def parse_day(value: str) -> date:
    """Return the calendar day of a planned meal.

    The backend stores a day without a time and sends it as midnight UTC.
    Converting that to local time moves it to the previous day west of UTC,
    so take the day exactly as it was sent.
    """
    return parse_dt(value).date()


def expires_between(item: dict[str, Any], first: date, last: date) -> bool:
    """True if a pantry item in stock expires on a day in ``first``..``last``.

    Expiry is a calendar day sent as midnight UTC. Comparing it with the
    current time dropped items on the very day they expire.
    """
    expires = item.get("expiresAt")
    if not expires or item.get("quantity", 1) in (0, None):
        return False
    try:
        return first <= parse_day(expires) <= last
    except (TypeError, ValueError):
        return False


def parse_dt(value: str) -> datetime:
    """Parse an ISO 8601 date or datetime string into a timezone-aware datetime."""
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return datetime.combine(
            date.fromisoformat(value), datetime.min.time(), tzinfo=UTC
        )


def enabled_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    """Return the linked Culiplan accounts that are not disabled, in any state."""
    return [
        e for e in hass.config_entries.async_entries(DOMAIN) if e.disabled_by is None
    ]


@callback
def async_set_account_user(
    hass: HomeAssistant, entry: ConfigEntry, ha_user_id: str | None
) -> None:
    """Set who uses an account; None means nobody in particular.

    A person uses one account, so choosing them here takes them off any other
    one. That also lets two people swap accounts.
    """
    for other in hass.config_entries.async_entries(DOMAIN):
        current = other.data.get(CONF_HA_USER_ID)
        wanted = ha_user_id if other.entry_id == entry.entry_id else current
        if other.entry_id != entry.entry_id and ha_user_id and current == ha_user_id:
            wanted = None
        if wanted == current:
            continue
        data = {k: v for k, v in other.data.items() if k != CONF_HA_USER_ID}
        if wanted:
            data[CONF_HA_USER_ID] = wanted
        hass.config_entries.async_update_entry(other, data=data)
    async_update_account_notice(hass)


@callback
def async_update_account_notice(
    hass: HomeAssistant, removed_entry_id: str | None = None
) -> None:
    """Tell administrators when an account still needs a person."""
    entries = [e for e in enabled_entries(hass) if e.entry_id != removed_entry_id]
    if len(entries) > 1 and not all(e.data.get(CONF_HA_USER_ID) for e in entries):
        ir.async_create_issue(
            hass,
            DOMAIN,
            "choose_account_users",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="choose_account_users",
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, "choose_account_users")
