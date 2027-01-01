"""
Culiplan HA cooking-mode services — Phase 3 (task-1397).

Seven services that wrap the /api/cooking-sessions backend:
    culiplan.start_cooking_mode     — POST /api/cooking-sessions
    culiplan.advance_cooking_step   — PATCH /api/cooking-sessions/:id  (+1 step)
    culiplan.set_recipe_timer       — PATCH /api/cooking-sessions/:id  (append timer)
    culiplan.cancel_recipe_timer    — PATCH /api/cooking-sessions/:id  (remove timer)
    culiplan.pause_cooking_mode     — PATCH /api/cooking-sessions/:id  (status=paused)
    culiplan.resume_cooking_mode    — PATCH /api/cooking-sessions/:id  (status=active)
    culiplan.complete_cooking_mode  — PATCH /api/cooking-sessions/:id  (status=completed)

Timers: Culiplan keeps them, recipe_timers.py rings when one is done.

Architecture:
    - 403 premium_required → async_create_premium_repair (same Repairs UI as task-1395).
    - No active session → HomeAssistantError for services that require one.
    - Tier enforcement lives ONLY on the backend (§11.1.5).
"""

from __future__ import annotations

import logging
from typing import Any, cast
from urllib.parse import quote
from uuid import uuid4

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .api import CuliplanApiClient
from .ai.types import PremiumRequiredError
from .const import DOMAIN
from .coordinator import CuliplanCoordinator
from .helpers import async_find_entry_id
from .repairs import async_create_premium_repair, async_resolve_premium_repair

_LOGGER = logging.getLogger(__name__)

# ─── Service names ────────────────────────────────────────────────────────────

SERVICE_START_COOKING_MODE = "start_cooking_mode"
SERVICE_ADVANCE_COOKING_STEP = "advance_cooking_step"
SERVICE_SET_RECIPE_TIMER = "set_recipe_timer"
SERVICE_CANCEL_RECIPE_TIMER = "cancel_recipe_timer"
SERVICE_PAUSE_COOKING_MODE = "pause_cooking_mode"
SERVICE_RESUME_COOKING_MODE = "resume_cooking_mode"
SERVICE_COMPLETE_COOKING_MODE = "complete_cooking_mode"

COOKING_SERVICES = (
    SERVICE_START_COOKING_MODE,
    SERVICE_ADVANCE_COOKING_STEP,
    SERVICE_SET_RECIPE_TIMER,
    SERVICE_CANCEL_RECIPE_TIMER,
    SERVICE_PAUSE_COOKING_MODE,
    SERVICE_RESUME_COOKING_MODE,
    SERVICE_COMPLETE_COOKING_MODE,
)

# ─── Voluptuous schemas ───────────────────────────────────────────────────────

START_COOKING_MODE_SCHEMA = vol.Schema(
    {
        vol.Required("recipe_id"): str,
        vol.Optional("servings"): vol.All(vol.Coerce(int), vol.Range(min=1, max=100)),
    }
)

ADVANCE_COOKING_STEP_SCHEMA = vol.Schema({})

SET_RECIPE_TIMER_SCHEMA = vol.Schema(
    {
        vol.Required("label"): str,
        vol.Required("duration_sec"): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=86400)
        ),
        vol.Optional("step_index"): vol.All(vol.Coerce(int), vol.Range(min=0)),
    }
)

CANCEL_RECIPE_TIMER_SCHEMA = vol.Schema(
    {
        vol.Required("label_or_id"): str,
    }
)

PAUSE_COOKING_MODE_SCHEMA = vol.Schema({})
RESUME_COOKING_MODE_SCHEMA = vol.Schema({})
COMPLETE_COOKING_MODE_SCHEMA = vol.Schema({})


# ─── Active-session helpers ───────────────────────────────────────────────────


async def _get_active_session(
    client: CuliplanApiClient,
) -> dict[str, Any]:
    """
    Fetch the active cooking session for the authenticated user.

    Raises HomeAssistantError if none exists.
    """
    try:
        session = await client.async_get_cooking_session()
    except PremiumRequiredError:
        raise
    except Exception as exc:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="cooking_session_fetch_failed",
            translation_placeholders={"error": str(exc)},
        ) from exc

    if session is None:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="no_active_cooking_session",
        )
    return session


async def _patch_session(
    client: CuliplanApiClient,
    session_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """PATCH /api/cooking-sessions/:id and handle structured errors."""
    try:
        result = cast(
            dict[str, Any],
            await client._patch(  # noqa: SLF001
                f"/api/cooking-sessions/{session_id}", payload
            ),
        )
        return result
    except PremiumRequiredError:
        raise
    except HomeAssistantError:
        raise
    except Exception as exc:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="cooking_session_update_failed",
            translation_placeholders={"error": str(exc)},
        ) from exc


# ─── Service registration ─────────────────────────────────────────────────────


def async_register_cooking_services(hass: HomeAssistant) -> None:
    """Register all cooking-mode HA services."""

    async def _async_account_for(
        call: ServiceCall,
    ) -> tuple[CuliplanApiClient, CuliplanCoordinator]:
        entry_id = await async_find_entry_id(hass, call.context)
        if not entry_id:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="not_configured",
            )
        account = hass.data[DOMAIN][entry_id]
        return account["client"], account["coordinator"]

    # ── 1. start_cooking_mode ─────────────────────────────────────────────────

    async def handle_start_cooking_mode(call: ServiceCall) -> None:
        client, coordinator = await _async_account_for(call)
        recipe_id: str = call.data["recipe_id"]
        servings: int | None = call.data.get("servings")

        try:
            # Culiplan wants the number of steps and servings up front.
            recipe = await client.async_get(f"/api/recipes/{quote(recipe_id, safe='')}")
            total_steps = len(recipe.get("instructions") or [])
            if not total_steps:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="recipe_without_steps",
                )
            payload: dict[str, Any] = {
                "recipeId": recipe_id,
                "servings": servings or int(recipe.get("servings") or 0) or 2,
                "totalSteps": total_steps,
                "surface": "HOME_ASSISTANT",
            }
            session = await client.async_post("/api/cooking-sessions", payload)
            async_resolve_premium_repair(hass, "cooking_mode")
            _LOGGER.info(
                "[culiplan] Cooking session started: id=%s recipe=%s step=%d/%d",
                session.get("id"),
                recipe_id,
                session.get("currentStep", 0),
                session.get("totalSteps", 0),
            )
            coordinator.async_show_cooking_session(session)
            hass.bus.async_fire(
                f"{DOMAIN}_cooking_session_started",
                {
                    "session_id": session.get("id"),
                    "recipe_id": recipe_id,
                    "current_step": session.get("currentStep", 0),
                    "total_steps": session.get("totalSteps", 0),
                },
            )
        except PremiumRequiredError as exc:
            async_create_premium_repair(hass, exc.feature, exc.upgrade_url)
            raise

    # ── 2. advance_cooking_step ───────────────────────────────────────────────

    async def handle_advance_cooking_step(call: ServiceCall) -> None:
        client, coordinator = await _async_account_for(call)
        session = await _get_active_session(client)
        current_step: int = session.get("currentStep", 0)
        total_steps: int = session.get("totalSteps", 1)

        if current_step >= total_steps - 1:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="cooking_already_last_step",
                translation_placeholders={
                    "current": str(current_step + 1),
                    "total": str(total_steps),
                },
            )

        updated = await _patch_session(
            client,
            session["id"],
            {"currentStep": current_step + 1, "surface": "HOME_ASSISTANT"},
        )
        _LOGGER.info(
            "[culiplan] Cooking step advanced: session=%s step=%d→%d",
            session["id"],
            current_step,
            current_step + 1,
        )
        coordinator.async_show_cooking_session(updated)
        hass.bus.async_fire(
            f"{DOMAIN}_cooking_step_advanced",
            {
                "session_id": session["id"],
                "previous_step": current_step,
                "current_step": current_step + 1,
                "total_steps": total_steps,
            },
        )

    # ── 3. set_recipe_timer ───────────────────────────────────────────────────

    async def handle_set_recipe_timer(call: ServiceCall) -> None:
        client, coordinator = await _async_account_for(call)
        session = await _get_active_session(client)
        label: str = call.data["label"]
        duration_sec: int = call.data["duration_sec"]
        step_index: int | None = call.data.get("step_index")

        new_timer: dict[str, Any] = {
            "id": uuid4().hex,
            "label": label,
            "durationSec": duration_sec,
            # Culiplan only accepts the "Z" notation.
            "startedAt": dt_util.utcnow()
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
        }
        if step_index is not None:
            new_timer["stepIndex"] = step_index

        existing_timers: list[dict[str, Any]] = list(session.get("timers", []))
        # Replace any timer with the same label (idempotent restart)
        existing_timers = [t for t in existing_timers if t.get("label") != label]
        existing_timers.append(new_timer)

        updated = await _patch_session(
            client,
            session["id"],
            {"timers": existing_timers},
        )
        coordinator.async_show_cooking_session(updated)
        _LOGGER.info(
            "[culiplan] Recipe timer set: session=%s label=%s duration=%ds",
            session["id"],
            label,
            duration_sec,
        )
        hass.bus.async_fire(
            f"{DOMAIN}_recipe_timer_started",
            {
                "session_id": session["id"],
                "label": label,
                "duration_sec": duration_sec,
            },
        )

    # ── 4. cancel_recipe_timer ────────────────────────────────────────────────

    async def handle_cancel_recipe_timer(call: ServiceCall) -> None:
        client, coordinator = await _async_account_for(call)
        session = await _get_active_session(client)
        label_or_id: str = call.data["label_or_id"]

        existing_timers: list[dict[str, Any]] = list(session.get("timers", []))
        # Match by id or label
        to_cancel = [
            t
            for t in existing_timers
            if t.get("id") == label_or_id or t.get("label") == label_or_id
        ]
        if not to_cancel:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="timer_not_found",
                translation_placeholders={"label_or_id": label_or_id},
            )

        remaining_timers = [
            t
            for t in existing_timers
            if t.get("id") != label_or_id and t.get("label") != label_or_id
        ]
        updated = await _patch_session(
            client, session["id"], {"timers": remaining_timers}
        )
        coordinator.async_show_cooking_session(updated)
        hass.bus.async_fire(
            f"{DOMAIN}_recipe_timer_cancelled",
            {
                "session_id": session["id"],
                "label_or_id": label_or_id,
            },
        )

    # ── 5. pause_cooking_mode ─────────────────────────────────────────────────

    async def handle_pause_cooking_mode(call: ServiceCall) -> None:
        client, coordinator = await _async_account_for(call)
        session = await _get_active_session(client)
        updated = await _patch_session(client, session["id"], {"status": "PAUSED"})
        coordinator.async_show_cooking_session(updated)
        _LOGGER.info("[culiplan] Cooking session paused: %s", session["id"])
        hass.bus.async_fire(
            f"{DOMAIN}_cooking_session_paused", {"session_id": session["id"]}
        )

    # ── 6. resume_cooking_mode ────────────────────────────────────────────────

    async def handle_resume_cooking_mode(call: ServiceCall) -> None:
        client, coordinator = await _async_account_for(call)
        session = await _get_active_session(client)
        if session.get("status") != "PAUSED":
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="no_paused_cooking_session",
            )
        updated = await _patch_session(client, session["id"], {"status": "ACTIVE"})
        coordinator.async_show_cooking_session(updated)
        _LOGGER.info("[culiplan] Cooking session resumed: %s", session["id"])
        hass.bus.async_fire(
            f"{DOMAIN}_cooking_session_resumed", {"session_id": session["id"]}
        )

    # ── 7. complete_cooking_mode ──────────────────────────────────────────────

    async def handle_complete_cooking_mode(call: ServiceCall) -> None:
        client, coordinator = await _async_account_for(call)
        session = await _get_active_session(client)
        await _patch_session(client, session["id"], {"status": "COMPLETED"})
        coordinator.async_show_cooking_session(None)
        _LOGGER.info("[culiplan] Cooking session completed: %s", session["id"])
        hass.bus.async_fire(
            f"{DOMAIN}_cooking_session_completed", {"session_id": session["id"]}
        )

    # ─── Register all seven ───────────────────────────────────────────────────

    registrations = [
        (
            SERVICE_START_COOKING_MODE,
            handle_start_cooking_mode,
            START_COOKING_MODE_SCHEMA,
        ),
        (
            SERVICE_ADVANCE_COOKING_STEP,
            handle_advance_cooking_step,
            ADVANCE_COOKING_STEP_SCHEMA,
        ),
        (SERVICE_SET_RECIPE_TIMER, handle_set_recipe_timer, SET_RECIPE_TIMER_SCHEMA),
        (
            SERVICE_CANCEL_RECIPE_TIMER,
            handle_cancel_recipe_timer,
            CANCEL_RECIPE_TIMER_SCHEMA,
        ),
        (
            SERVICE_PAUSE_COOKING_MODE,
            handle_pause_cooking_mode,
            PAUSE_COOKING_MODE_SCHEMA,
        ),
        (
            SERVICE_RESUME_COOKING_MODE,
            handle_resume_cooking_mode,
            RESUME_COOKING_MODE_SCHEMA,
        ),
        (
            SERVICE_COMPLETE_COOKING_MODE,
            handle_complete_cooking_mode,
            COMPLETE_COOKING_MODE_SCHEMA,
        ),
    ]
    for name, handler, schema in registrations:
        if not hass.services.has_service(DOMAIN, name):
            hass.services.async_register(DOMAIN, name, handler, schema=schema)

    _LOGGER.debug("[culiplan] Registered %d cooking-mode services", len(registrations))


def async_unregister_cooking_services(hass: HomeAssistant) -> None:
    """Unregister all cooking-mode HA services."""
    for name in COOKING_SERVICES:
        if hass.services.has_service(DOMAIN, name):
            hass.services.async_remove(DOMAIN, name)
