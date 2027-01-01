"""Keep the Culiplan sign-in alive when an answer gets lost on the way.

Culiplan replaces the refresh token at every refresh. If its answer never
arrives, Home Assistant still holds the previous token. Culiplan repeats the
same answer for that token, but only for 60 seconds; after that it refuses it
and the user has to sign in again. So a refresh that got no answer is tried
again within that minute, instead of whenever the next request comes along.
"""

from __future__ import annotations

import asyncio
import logging
from time import monotonic

import aiohttp
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.config_entry_oauth2_flow import OAuth2Session

_LOGGER = logging.getLogger(__name__)

# Home Assistant itself waits up to 5 minutes for the token endpoint. The last
# attempt has to start within 60 seconds of the first: 15 + 3 + 15 + 10 = 43.
REFRESH_TIMEOUT = 15
REFRESH_RETRY_DELAYS = (3, 10)

# A proxy that lost the answer of the server behind it.
_ANSWER_LOST_STATUSES = (502, 504)


async def async_ensure_signed_in(session: OAuth2Session) -> None:
    """Refresh the access token if needed.

    Raises ConfigEntryAuthFailed when Culiplan refuses the refresh token: only
    signing in again helps. Raises ConfigEntryNotReady for anything temporary.
    """
    started = monotonic()
    for attempt, delay in enumerate((*REFRESH_RETRY_DELAYS, None)):
        try:
            async with asyncio.timeout(REFRESH_TIMEOUT):
                await session.async_ensure_token_valid()
            if attempt:
                _expire_sooner(session, monotonic() - started)
            return
        except aiohttp.ClientResponseError as err:
            # 408 and 429 say "later", not "never": they must not sign anyone out.
            if 400 <= err.status < 500 and err.status not in (408, 429):
                raise ConfigEntryAuthFailed(
                    "Culiplan rejected the OAuth refresh token; reauthentication required"
                ) from err
            if delay is None or err.status not in _ANSWER_LOST_STATUSES:
                raise ConfigEntryNotReady(
                    f"Culiplan token endpoint returned {err.status}"
                ) from err
        except (aiohttp.ClientError, TimeoutError) as err:
            if delay is None:
                raise ConfigEntryNotReady(
                    f"Could not reach the Culiplan token endpoint: {err!r}"
                ) from err
        _LOGGER.debug("No answer to the token refresh; trying again in %s s", delay)
        await asyncio.sleep(delay)


async def async_renew(session: OAuth2Session, refused: str) -> None:
    """Get a new access token after Culiplan refused this one.

    A wrong clock, after a power cut for example, makes an old token look valid.
    """
    if session.token["access_token"] == refused:
        _set_expiry(session, 0)
    await async_ensure_signed_in(session)


def _expire_sooner(session: OAuth2Session, seconds: float) -> None:
    """Count the lifetime of a repeated token from the first attempt.

    Culiplan repeats its answer unchanged, "valid for 15 minutes" included.
    Using the token too long gets a refusal that looks like being signed out.
    """
    _set_expiry(session, session.token["expires_at"] - seconds)


def _set_expiry(session: OAuth2Session, expires_at: float) -> None:
    entry = session.config_entry
    token = {**session.token, "expires_at": expires_at}
    session.hass.config_entries.async_update_entry(
        entry, data={**entry.data, "token": token}
    )
