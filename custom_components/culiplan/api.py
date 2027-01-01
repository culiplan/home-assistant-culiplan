"""OAuth-aware async HTTP client for the Culiplan API."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import date
from typing import Any, cast

from aiohttp import ClientResponse, ClientSession, ClientTimeout

from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError

from .ai.types import PremiumRequiredError
from .const import BASE_URL, DOMAIN

_LOGGER = logging.getLogger(__name__)

_PANTRY_MAX_PAGES = 10

# Long enough for an answer that an AI model has to write.
_TIMEOUT = ClientTimeout(total=90, sock_connect=15)


def _pantry_row(row: dict[str, Any]) -> dict[str, Any]:
    """Add the flat ``name`` and ``expiresAt`` to a backend pantry row."""
    item = row.get("pantryItem") or {}
    return {
        **row,
        "name": row.get("name") or item.get("name"),
        "expiresAt": row.get("expiresAt") or row.get("expirationDate"),
    }


class CuliplanApiClient:
    """Client for the Culiplan REST API."""

    def __init__(
        self,
        session: ClientSession,
        access_token: str,
        *,
        token_provider: Callable[..., Awaitable[str]] | None = None,
    ) -> None:
        self._session = session
        self._access_token = access_token
        # When supplied, an async callable that ensures the OAuth token is
        # valid (refreshing if near expiry) and returns the current access
        # token. Every request resolves the token through this so long-lived
        # entries don't 401 once the captured token ages past its TTL — which
        # otherwise forces a full reauth on the next event-driven REST call or
        # user service invocation. Called with the token that was refused, it
        # returns a new one.
        self._token_provider = token_provider

    async def async_get_access_token(self) -> str:
        """Return a currently-valid access token, refreshing if needed."""
        if self._token_provider is not None:
            self._access_token = await self._token_provider()
        return self._access_token

    async def _async_headers(self) -> dict[str, str]:
        """Build auth headers with a freshly-validated token."""
        await self.async_get_access_token()
        return self._headers()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    # ─── Read ────────────────────────────────────────────────────────────────

    async def async_get_user(self) -> dict[str, Any]:
        return cast(dict[str, Any], await self._get("/api/users/me"))

    async def async_get_meal_plans(
        self,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch meal plans and normalise to a single-plan list shape.

        Without dates the backend returns its default window (the last 7 days
        plus the next 14). Pass both ``start_date`` and ``end_date`` to ask
        for a specific range (used by the first-week hint's history check).

        The backend returns a date-grouped structure:
            { "<YYYY-MM-DD>": { "<slot>": [ <entry>, ... ], ... }, ... }

        A Culiplan user has one continuous meal-plan timeline, not one plan
        per date. We expose it as exactly one plan with all entries flattened
        into a single ``slots`` list. This produces one ``calendar.culiplan``
        entity with N events, regardless of how many dates the backend
        returns.

            [
              {
                "id":    "current",
                "name":  "Meal Plan",
                "slots": [
                  { "id": <entry.id>, "date": "<YYYY-MM-DDT…>",
                    "title": <recipe title or slot>, "course": <mealSlot>,
                    "recipeId": <entry.recipeId>, "servings": null },
                  ...
                ],
              }
            ]

        The plan is always emitted (even with an empty ``slots`` list) so the
        calendar entity identity stays stable across refreshes.

        A bare list-of-dicts response (legacy / test doubles) is returned
        as-is so unit tests injecting the old shape keep working.
        """
        path = "/api/meal-plans"
        if start_date is not None and end_date is not None:
            path += (
                f"?startDate={start_date.isoformat()}&endDate={end_date.isoformat()}"
            )
        raw = await self._get(path)

        # Legacy / test-double path: bare list already in the expected shape.
        if isinstance(raw, list):
            return cast(list[dict[str, Any]], raw)

        if not isinstance(raw, dict):
            _LOGGER.warning(
                "async_get_meal_plans: unexpected response type %s", type(raw)
            )
            return []

        # Grouped dict path: { date_str: { slot_name: [entry, ...] } }
        slots: list[dict[str, Any]] = []
        for date_str, slots_by_name in raw.items():
            if not isinstance(slots_by_name, dict):
                continue
            for slot_name, entries in slots_by_name.items():
                if not isinstance(entries, list):
                    continue
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    # Backend stores the date as a full ISO timestamp on the
                    # entry; fall back to the dict-key date if absent.
                    entry_date: Any = entry.get("date") or f"{date_str}T12:00:00Z"
                    if not isinstance(entry_date, str):
                        entry_date = str(entry_date)
                    recipe = entry.get("recipe") or {}
                    title: str = recipe.get("title") or entry.get("title") or slot_name
                    slots.append(
                        {
                            "id": entry.get("id", f"{date_str}-{slot_name}"),
                            "date": entry_date,
                            "title": title,
                            "course": entry.get("mealSlot", slot_name),
                            "recipeId": entry.get("recipeId"),
                            "servings": entry.get("servings"),
                        }
                    )

        return [
            {
                "id": "current",
                "name": "Meal Plan",
                "slots": slots,
            }
        ]

    async def async_get_shopping_lists(self) -> list[dict[str, Any]]:
        """
        Return the user's shopping list as a single-element list, matching the
        HA todo entity model.

        The Culiplan backend has one shopping list per user (or one
        household-shared list); the REST endpoint returns a flat array of
        ``ShoppingListItem`` records. We wrap that into a single synthetic
        list with id ``"default"`` so coordinator/todo can keep using a
        ``list[dict]`` shape without leaking the impedance mismatch.
        """
        items = await self._get("/api/shopping-list")
        if not isinstance(items, list):  # an error page of a proxy, for example
            raise ValueError("Culiplan sent something else than a shopping list")
        return [{"id": "default", "name": "Shopping List", "items": items}]

    async def async_get_pantry_items(self) -> list[dict[str, Any]]:
        """Return the user's pantry stock as a flat list.

        Backend endpoint is paginated (``GET /api/pantry/stock``, at most 100
        per page) and nests the name under ``pantryItem`` and the expiry under
        ``expirationDate``. Every reader in this integration uses ``name`` and
        ``expiresAt``, so the rows are translated here, in one place.
        """
        items: list[dict[str, Any]] = []
        for page in range(1, _PANTRY_MAX_PAGES + 1):
            response = await self._get(f"/api/pantry/stock?limit=100&page={page}")
            if isinstance(response, dict):
                rows = response.get("data")
                pagination = response.get("pagination") or {}
            else:
                rows, pagination = response, {}
            if not isinstance(rows, list):
                break
            items.extend(_pantry_row(row) for row in rows if isinstance(row, dict))
            if not pagination.get("hasNextPage"):
                break
        return items

    async def async_get_cooking_session(self) -> dict[str, Any] | None:
        """Return the active or paused cooking session, or None.

        ``GET /api/cooking-sessions`` answers with the session itself or null.
        """
        session = await self._get("/api/cooking-sessions")
        return session if isinstance(session, dict) and session.get("id") else None

    async def async_get_energy_today(self) -> dict[str, Any]:
        """Fetch today's estimated kWh for planned recipes (task-1399)."""
        return cast(dict[str, Any], await self._get("/api/ha/energy/today"))

    # ─── Shopping list mutations ─────────────────────────────────────────────
    # The backend exposes a flat, single-list API (POST /api/shopping-list
    # accepts {items: [...]}, PATCH/DELETE target /api/shopping-list/:id).
    # ``list_id`` is preserved in the signatures for callers in todo.py but
    # is ignored — see async_get_shopping_lists for context.

    async def async_add_shopping_item(
        self, list_id: str, name: str, quantity: str | None = None
    ) -> dict[str, Any]:
        item: dict[str, Any] = {"name": name}
        if quantity:
            item["quantity"] = quantity
        created = await self._post("/api/shopping-list", {"items": [item]})
        if isinstance(created, list) and created:
            return cast(dict[str, Any], created[0])
        return cast(dict[str, Any], created)

    async def async_update_shopping_item(
        self, list_id: str, item_id: str, completed: bool, name: str | None = None
    ) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            await self._patch(
                f"/api/shopping-list/{item_id}",
                {"checked": completed, **({"name": name} if name else {})},
            ),
        )

    async def async_remove_shopping_item(self, list_id: str, item_id: str) -> None:
        await self._delete(f"/api/shopping-list/{item_id}")

    # ─── Pantry mutations ────────────────────────────────────────────────────

    async def async_add_pantry_item(
        self,
        name: str,
        quantity: float | None = None,
        unit: str | None = None,
        location: str | None = None,
        expiration_days: int | None = None,
        *,
        language: str | None = None,
        timezone: str | None = None,
    ) -> dict[str, Any]:
        """Add stock of an item to the user's pantry.

        Routed through the voice-tool executor (``POST /api/voice/execute``
        with ``toolName=add_to_pantry`` — the same tool the mobile voice
        assistant uses) rather than the raw ``POST /api/pantry/items``
        create endpoint, because only the voice tool does what a spoken
        "add milk to the fridge" needs:

        * name normalisation / dedup — it matches an existing catalog item
          by canonical key first (spelling, plural and language variants),
          then case-insensitively by name, and only creates a new item when
          neither hits; ``/api/pantry/items`` always inserts a new row.
        * it creates the ``PantryStock`` row (quantity / unit / location /
          expiry) — ``/api/pantry/items`` only creates the catalog entry with
          no stock, so nothing would actually show up "in the fridge".
        * a 60 s retry-dedup window merges a re-issued voice command into the
          just-created stock instead of double-adding.
        * a localised ``speakableResponse`` (language taken from the body,
          falling back to the profile language) ready for Assist.

        The endpoint accepts the integration's OAuth bearer, needs no extra
        scope, is free-tier, and is rate-limited to 20 req/h per IP.

        Response shape: ``{success, data: {success, name, quantity, unit,
        location}, speakableResponse, processingTime}`` — note a rejected
        tool call comes back as HTTP 200 with ``success: false``; callers
        must check it (see services._call_pantry_add).
        """
        params: dict[str, Any] = {"name": name}
        if quantity is not None:
            params["quantity"] = quantity
        if unit:
            params["unit"] = unit
        if location:
            params["location"] = location
        if expiration_days is not None:
            params["expirationDays"] = expiration_days
        return await self.async_execute_voice_tool(
            "add_to_pantry", params, language=language, timezone=timezone
        )

    # ─── Voice tools ─────────────────────────────────────────────────────────

    async def async_execute_voice_tool(
        self,
        tool_name: str,
        params: dict[str, Any],
        *,
        language: str | None = None,
        timezone: str | None = None,
    ) -> dict[str, Any]:
        """Run one tool from the backend voice-tool registry.

        ``POST /api/voice/execute`` — the same executor the mobile voice
        assistant, Siri and Google Assistant use. Free tier, no extra OAuth
        scope, 20 req/h per IP. ``tool_name`` must exist by that exact name
        in the backend's ``voiceToolRegistry.ts``; ``params`` keys must match
        the tool's declared parameter names (e.g. ``name`` for
        ``add_to_shopping_list``).

        Response: ``{success, data, speakableResponse, processingTime}``. A
        rejected call (unknown tool, handler error) is HTTP 200 with
        ``success: false`` and a spoken error in ``speakableResponse`` —
        callers must check it.
        """
        body: dict[str, Any] = {
            "toolName": tool_name,
            "params": params,
            "source": "home_assistant",
        }
        if language:
            body["language"] = language
        if timezone:
            # IANA zone (``hass.config.time_zone``). The backend resolves
            # "today", "tomorrow" and "expires in N days" as calendar dates
            # in this zone; without it, it falls back to the profile timezone
            # synced from the mobile app, then UTC — which puts an expiry a
            # day early for anyone east of Greenwich adding items before
            # their UTC offset has elapsed that morning.
            body["timezone"] = timezone
        return cast(dict[str, Any], await self._post("/api/voice/execute", body))

    async def async_call_voice_tool(
        self, tool_name: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        """Run a Cloud-AI intent on ``POST /api/voice/ha-assist``.

        Only ``suggest_meal`` and ``fill_shopping_list`` are accepted there,
        and it needs Premium + the ``ai:suggestions`` scope. Used by the AI
        dispatcher (services._run_cloud_intent, ai/service.py) — NOT for
        the data-fetch Assist intents, which go through
        async_execute_voice_tool.
        """
        return cast(
            dict[str, Any],
            await self._post(
                "/api/voice/ha-assist", {"tool": tool_name, "params": params}
            ),
        )

    # ─── Generic helpers (used by AI dispatcher service + Phase 2 services) ──

    async def async_get(self, path: str) -> Any:
        """Generic GET — used by Phase 2 service layer (tasks 1378, 1380)."""
        return await self._get(path)

    async def async_post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Generic POST — used by AI dispatcher (1387) and Phase 2 services (1376, 1379)."""
        return cast(dict[str, Any], await self._post(path, payload))

    # ─── HTTP helpers ────────────────────────────────────────────────────────

    @asynccontextmanager
    async def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> AsyncIterator[ClientResponse]:
        """Send a request; when the token is refused, once more with a new one."""
        body = {} if payload is None else {"json": payload}
        send = getattr(self._session, method)
        headers = await self._async_headers()
        refused = self._access_token
        async with send(
            f"{BASE_URL}{path}", headers=headers, timeout=_TIMEOUT, **body
        ) as resp:
            if resp.status != 401 or self._token_provider is None:
                yield resp
                return
        self._access_token = await self._token_provider(refused)
        async with send(
            f"{BASE_URL}{path}", headers=self._headers(), timeout=_TIMEOUT, **body
        ) as resp:
            yield resp

    async def _get(self, path: str) -> Any:
        async with self._request("get", path) as resp:
            self._raise_for_status(resp.status, path)
            if resp.status == 403:
                await self._async_refusal(resp)
            resp.raise_for_status()
            return await resp.json()

    async def _post(self, path: str, payload: dict[str, Any]) -> Any:
        async with self._request("post", path, payload) as resp:
            self._raise_for_status(resp.status, path)
            if resp.status == 403:
                body = await self._async_refusal(resp)
                # Non-premium 403 (e.g. forbidden scope) — raise as generic HA error
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="api_forbidden",
                    translation_placeholders={"path": path, "body": str(body)},
                )
            resp.raise_for_status()
            return await resp.json()

    async def _post_raw(self, path: str, payload: dict[str, Any]) -> Any:
        """POST that preserves error response body in the raised exception message.

        Used by Phase 2 services so structured error bodies (e.g. 403 premium_required,
        404 PANTRY_ITEM_NOT_FOUND) can be parsed by the service layer.
        """
        import json as _json

        async with self._request("post", path, payload) as resp:
            self._raise_for_status(resp.status, path)
            if not resp.ok:
                try:
                    body = await resp.json()
                    body_str = _json.dumps(body)
                except Exception:
                    body_str = await resp.text()
                raise Exception(f"{resp.status} {body_str}")
            return await resp.json()

    async def _patch(self, path: str, payload: dict[str, Any]) -> Any:
        async with self._request("patch", path, payload) as resp:
            self._raise_for_status(resp.status, path)
            if resp.status == 403:
                await self._async_refusal(resp)
            resp.raise_for_status()
            return await resp.json()

    async def _delete(self, path: str) -> None:
        async with self._request("delete", path) as resp:
            self._raise_for_status(resp.status, path)
            resp.raise_for_status()

    @staticmethod
    async def _async_refusal(resp: ClientResponse) -> dict[str, Any]:
        """Return why Culiplan refused; raise when the account lacks the feature."""
        try:
            body: dict[str, Any] = await resp.json()
        except Exception:  # noqa: BLE001
            body = {}
        if body.get("error") == "premium_required":
            raise PremiumRequiredError(
                feature=body.get("feature", "unknown"),
                upgrade_url=body.get(
                    "upgradeUrl", "https://culiplan.com/premium?source=ha"
                ),
            )
        return body

    @staticmethod
    def _raise_for_status(status: int, path: str) -> None:
        """Convert 401 to ConfigEntryAuthFailed so HA triggers re-auth flow."""
        if status == 401:
            raise ConfigEntryAuthFailed(
                f"Culiplan token expired or revoked (401 on {path})"
            )
