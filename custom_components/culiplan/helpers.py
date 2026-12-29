"""Shared helpers for the Culiplan integration."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from homeassistant.auth import EVENT_USER_REMOVED
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
)
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import (
    CONF_CHOSEN_USERS,
    CONF_HA_USER_ID,
    CONF_PERSONAL,
    DOMAIN,
    MANIFEST_VERSION,
)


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


class NoAccountForPersonError(HomeAssistantError):
    """The person asking has no Culiplan account of their own in this home."""

    def __init__(self) -> None:
        super().__init__(
            translation_domain=DOMAIN, translation_key="no_account_for_person"
        )


async def async_find_entry_id(
    hass: HomeAssistant, context: Context | None
) -> str | None:
    """Return the running account to use for a service, voice command or tool.

    A known person gets the same account as in the panel, never someone else's.
    An automation has no person: it uses the running account that was linked
    first. Not the one that started first: that can differ after every restart.
    System users (Home Assistant itself, add-ons) are not people either.
    """
    running = hass.data.get(DOMAIN, {})
    accounts = enabled_entries(hass)
    fallback = next(
        (e.entry_id for e in accounts if e.entry_id in running),
        next(iter(running), None),
    )
    user_id = getattr(context, "user_id", None)
    if not fallback or not isinstance(user_id, str):
        return fallback
    if len(accounts) == 1 and is_shared(accounts[0]):
        return fallback
    user = await hass.auth.async_get_user(user_id)
    if user is None or user.system_generated:
        return fallback
    for entry in accounts:
        if entry.data.get(CONF_HA_USER_ID) == user_id:
            return entry.entry_id if entry.entry_id in running else None
    raise NoAccountForPersonError


def is_shared(entry: ConfigEntry) -> bool:
    """True if the whole home uses this account."""
    return not entry.data.get(CONF_PERSONAL) and not entry.data.get(CONF_HA_USER_ID)


@callback  # type: ignore[untyped-decorator]
def _async_store_person(
    hass: HomeAssistant, entry: ConfigEntry, ha_user_id: str | None, personal: bool
) -> None:
    data = {
        k: v
        for k, v in entry.data.items()
        if k not in (CONF_HA_USER_ID, CONF_PERSONAL, CONF_CHOSEN_USERS)
    }
    if ha_user_id:
        data[CONF_HA_USER_ID] = ha_user_id
    if personal:
        data[CONF_PERSONAL] = True
    if data != entry.data:
        hass.config_entries.async_update_entry(entry, data=data)


@callback  # type: ignore[untyped-decorator]
def async_set_account_user(
    hass: HomeAssistant, entry: ConfigEntry, ha_user_id: str | None
) -> None:
    """Set who uses an account; None means nobody, not everybody.

    A person uses one account, so choosing them here takes them off any other
    one. That also lets two people swap accounts.
    """
    if ha_user_id:
        for other in hass.config_entries.async_entries(DOMAIN):
            if (
                other.entry_id != entry.entry_id
                and other.data.get(CONF_HA_USER_ID) == ha_user_id
            ):
                _async_store_person(hass, other, None, personal=True)
    _async_store_person(hass, entry, ha_user_id, personal=True)


@callback  # type: ignore[untyped-decorator]
def async_share_account(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Open an account to the whole home."""
    _async_store_person(hass, entry, None, personal=False)


@callback  # type: ignore[untyped-decorator]
def async_check_accounts(hass: HomeAssistant) -> None:
    """Keep the people and the notice right after any change to the accounts."""
    entries = hass.config_entries.async_entries(DOMAIN)
    for entry in entries:
        for entry_id, ha_user_id in entry.data.get(CONF_CHOSEN_USERS, {}).items():
            # "new" is the account being added: it had no id yet in the form.
            chosen = (
                entry
                if entry_id == "new"
                else hass.config_entries.async_get_entry(entry_id)
            )
            if chosen:
                async_set_account_user(hass, chosen, ha_user_id)
    # From the second account on nothing is shared by itself. The mark stays when
    # an account is removed: what is left may be someone else's.
    if len(entries) > 1:
        for entry in entries:
            if is_shared(entry):
                async_set_account_user(hass, entry, None)

    if any(
        not is_shared(e) and not e.data.get(CONF_HA_USER_ID)
        for e in enabled_entries(hass)
    ):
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


async def async_watch_accounts(hass: HomeAssistant) -> None:
    """Check the accounts now and whenever an account or a person changes."""

    @callback  # type: ignore[untyped-decorator]
    def _account_changed(_change: ConfigEntryChange, entry: ConfigEntry) -> None:
        if entry.domain == DOMAIN:
            async_check_accounts(hass)

    @callback  # type: ignore[untyped-decorator]
    def _forget_user(ha_user_id: str) -> None:
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_HA_USER_ID) == ha_user_id:
                async_set_account_user(hass, entry, None)

    @callback  # type: ignore[untyped-decorator]
    def _user_removed(event: Event) -> None:
        _forget_user(event.data["user_id"])

    # Culiplan stays loaded until Home Assistant stops, so neither is undone.
    async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, _account_changed)
    hass.bus.async_listen(EVENT_USER_REMOVED, _user_removed)
    for entry in hass.config_entries.async_entries(DOMAIN):
        user_id = entry.data.get(CONF_HA_USER_ID)
        if user_id and await hass.auth.async_get_user(user_id) is None:
            _forget_user(user_id)
    async_check_accounts(hass)
