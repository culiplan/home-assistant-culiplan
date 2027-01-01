# Culiplan for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/release/culiplan/home-assistant-culiplan.svg)](https://github.com/culiplan/home-assistant-culiplan/releases)
[![License](https://img.shields.io/github/license/culiplan/home-assistant-culiplan.svg)](LICENSE)

Bring your [Culiplan](https://culiplan.com) meal planning account into Home Assistant.

> **Phase 3** — Cooking Mode card (`culiplan-cooking-mode`) is now live. Calendar, to-do,
> sensor entities, Assist intents and the full Lovelace card pack (Kitchen Dashboard + Pantry
> Tracker + Cooking Mode) are available. Report issues at [GitHub Issues](https://github.com/culiplan/home-assistant-culiplan/issues).

---

## Features

### Entities

| Entity | Description |
|---|---|
| `calendar.culiplan_meal_plan` | One event per planned meal; dinner-party events included |
| `todo.culiplan_shopping_list` | Active shopping list — items can be checked off or added |
| `sensor.culiplan_meals_today` | Number of meals planned today |
| `sensor.culiplan_shopping_items` | Count of unchecked shopping list items |
| `sensor.culiplan_expiring_pantry` | Pantry items expiring within 3 days |
| `sensor.culiplan_planned_kwh_today` | Estimated cooking energy (kWh) for today's planned meals — Phase 3 |

### Voice (Assist)

The integration ships its Assist sentences for English, Dutch, German, French and Spanish. Home Assistant only reads sentence files from `<config>/custom_sentences/<lang>/`, so on every setup the integration copies its files there as `custom_sentences/<lang>/culiplan.yaml` (only when missing or changed) and calls `conversation.reload` so they take effect immediately. If the reload is not possible (for example, the conversation integration is not loaded yet), a Home Assistant restart or a manual `conversation.reload` service call picks them up. The files are **not** removed when the integration is unloaded or removed, so any edits you made survive; delete them yourself if you no longer want them.

Example sentences (English; the other languages have equivalents):

| Intent | Say |
|---|---|
| What's for dinner | "what's for dinner tonight", "what am I cooking today", "what's on the menu" |
| This week's meals | "what's planned this week", "what's for dinner tomorrow" |
| Shopping list | "what do I need to buy", "show my shopping list" |
| Add to shopping list | "add bread to my shopping list", "I need to buy milk" |
| What's in my pantry | "what's in my pantry", "what can I cook with what I have" |
| Expiring soon | "what's expiring soon", "what should I use up" |
| Add to pantry | "add milk to the fridge", "put bread in the freezer", "add rice to my pantry", "I bought apples" (location optional, defaults to pantry) |
| Cooking mode | "next step", "start the pasta timer for 600 seconds", "cancel the pasta timer" |

### Services

| Service | Description |
|---|---|
| `culiplan.pantry_add` | Add an item to your pantry stock (name, optional quantity / unit / location / expiration_days). Free. |
| `culiplan.pantry_decrement` | Decrement stock for a barcode (FEFO); unknown barcodes raise a Repairs issue. Free. |
| `culiplan.pantry_expiring_items` | Fire `culiplan_pantry_expiring_result` with the items expiring within a window. Free. |
| `culiplan.scale_tonight_servings` | Scale tonight's servings to the number of people present. |
| `culiplan.suggest_meal` / `culiplan.fill_shopping_list` / `culiplan.generate_blueprint` | AI services: Cloud, BYOK or Local AI. |
| `culiplan.start_cooking_mode`, `advance_cooking_step`, `set_recipe_timer`, `cancel_recipe_timer`, `pause_cooking_mode`, `resume_cooking_mode`, `complete_cooking_mode` | Guided cooking-session controls. |

### Lovelace Card Pack

Three custom cards with Culiplan's mobile design language, installed automatically alongside
the integration. See [lovelace/README.md](lovelace/README.md) for installation details.

| Card | Type | Description |
|---|---|---|
| Kitchen Dashboard | `custom:culiplan-kitchen-dashboard` | Today's meals with recipe image, servings, time and shopping shortcut |
| Pantry Tracker | `custom:culiplan-pantry-tracker` | Tile grid with expiry warnings, low-stock indicator and inline actions |
| Cooking Mode | `custom:culiplan-cooking-mode` | Step-by-step cooking session: step list, active timers, voice "next step" shortcut |

**Four pre-configured dashboard YAMLs** ship in `lovelace/dashboards/`:
- `kitchen-tablet.yaml` — 10" landscape tablet, three-column layout
- `phone-quick-view.yaml` — single-column mobile view
- `voice-pe-companion.yaml` — wall display / Voice PE companion
- `energy-meal-cost.yaml` — planned kWh gauge + history graph (Phase 3, requires `sensor.culiplan_planned_kwh_today`)

**Design tokens** (`lovelace/tokens.css`) are `:root`-scoped so users can override the brand
colour and any token via [card-mod](https://github.com/thomasloven/lovelace-card-mod).

---

## Installation

Needs Home Assistant 2025.2 or newer.

### Via HACS (recommended)

1. Open **HACS** in Home Assistant.
2. Search for **Culiplan** and click **Download**.
3. Restart Home Assistant.
4. Go to **Settings → Devices & Services → Add Integration → Culiplan**.

Culiplan is in the HACS default store (since July 2026), so no custom repository is needed.

### Manual

Copy `custom_components/culiplan/` into your HA `custom_components/` directory and restart.
After that the integration updates itself from GitHub Releases, no terminal or HACS required. Home Assistant does not restart by itself: a message under **Settings** asks you to, when it suits you. The screens in the Culiplan panel come from culiplan.com and are always up to date, without an update or restart.

---

## Setup

1. Go to **Settings → Devices & Services → Add Integration** and pick **Culiplan**.
2. A browser window opens. Log in with your Culiplan account (or create one, it's free) and approve access.
3. That's it. You land back in Home Assistant and the entities appear within a few seconds. Cloud AI is on by default; you can change it later (see [AI Modes](#ai-modes)).

If you also use the Mealie integration in Home Assistant, you get one extra, optional step to import your Mealie recipes.

**Browser doesn't return to Home Assistant after you approve?** Set an external URL (**Settings → System → Network**) or enable [My Home Assistant](https://my.home-assistant.io/), then add the integration again.

**Nothing planned yet?** A new Culiplan account starts with an empty meal plan, so the calendar and meal sensors stay at zero. Home Assistant shows a one-time "Plan your first week in Culiplan" notice under **Settings → Repairs** with a link to the [planner](https://culiplan.com/menu-plan). Plan a few meals there and the calendar fills automatically; the notice disappears by itself.

---

## AI Modes

Culiplan supports three AI execution modes. New installs start on **Cloud AI**. To switch, open **Settings → Devices & Services → Culiplan → Configure** and turn on **Change AI mode**:

### Cloud AI (default)

Culiplan's servers process AI requests on your behalf.

- **Requires:** A Culiplan account (free).
- **Privacy:** Prompt content (your voice commands) travels to `api.culiplan.com`. No data is sold or shared with third parties. See the [privacy policy](https://culiplan.com/privacy).
- **Cost:** Included in your free Culiplan account; no AI API costs for you.

### Bring Your Own Key (BYOK)

Your API key is stored exclusively in Home Assistant's local secrets store. AI calls go directly from your HA install to the AI provider — Culiplan is not in the network path.

- **Requires:** An account with OpenAI, Anthropic, or Google AI Studio.
- **Privacy:** Your API key and prompt content never reach Culiplan's servers. Zero-custody — Culiplan has nothing to lose.
- **Cost:** You pay the AI provider directly at their published token rates. For typical household use this is a few euro cents per month.
- **Free to use.**

### Local AI

Requests go to your own Ollama or LM Studio instance on your local network.

- **Requires:** A running local LLM server (e.g., `ollama serve`).
- **Privacy:** All AI processing stays on your hardware. Nothing leaves your home network.
- **Cost:** Your electricity and hardware costs only.
- **Free to use.**

---

## Privacy

Culiplan is a European company (Belgium) built with privacy-by-design as a first principle.

- **Telemetry:** The only signal sent to Culiplan beyond normal API traffic is a single boolean (`homeAssistantLinked: true`) set when OAuth completes. No install metrics, no usage statistics, no version reporting.
- **HA event payloads:** Socket.IO events carry entity IDs only — no recipe titles, no ingredient lists, no personal content — the integration refetches details via OAuth-scoped REST calls.
- **BYOK keys:** Never transmitted to or stored on Culiplan infrastructure.
- **Full policy:** [culiplan.com/privacy](https://culiplan.com/privacy)

---

## Automations

Example: notify when dinner is in 30 minutes.

```yaml
trigger:
  - platform: calendar
    event: start
    entity_id: calendar.culiplan_meal_plan
    offset: "-0:30:00"
action:
  - service: notify.mobile_app_my_phone
    data:
      message: "Dinner starting in 30 minutes: {{ trigger.calendar_event.summary }}"
```

---

## What works (v0.3.1)

Full feature surface as of 2026-06-05:

- **OAuth 2.1 PKCE account linking** — first-install dialog is skipped via auto-imported credential.
- **Reconfigure flow** with same-account guard (wrong-account aborts cleanly).
- **Calendar entity** — one entity (`calendar.culiplan_meal_plan`) with N meal-plan events.
- **Shopping list todo entity** — two-way sync; `HassListAddItem` standard intent works ("add milk to my shopping list").
- **Sensors** — meals planned this week, shopping items count, expiring pantry items, planned kWh today (opt-in).
- **Binary sensors** — pantry has expiring items, dinner party active (opt-in).
- **Lovelace card pack** — Kitchen Dashboard, Pantry Tracker, Cooking Mode + a drop-in welcome card.
- **Cooking Mode** — active-session reader with step list + timer mirroring; `culiplan.advance_cooking_step`, `pause_cooking_session`, `set_servings`, etc.
- **Sidebar panel** — vanilla web component, embed-mode (hides duplicate Culiplan chrome inside the iframe), HA theme tokens bridged via postMessage (dark mode follows).
- **AI services** — `culiplan.suggest_meal`, `culiplan.fill_shopping_list`, `culiplan.generate_blueprint` with three modes:
  - Cloud (included in your Culiplan account)
  - BYOK (your own OpenAI / Anthropic / Google key, stored in HA only)
  - Local (Ollama / LM Studio on your LAN)
- **Pantry services** — `culiplan.pantry_add` ("add milk to the fridge" from an automation), `culiplan.pantry_decrement` (barcode scan), `culiplan.pantry_expiring_items`.
- **`llm.API` registration** — seven Culiplan tools (`get_meal_plan`, `suggest_meal`, `add_to_shopping_list`, `find_recipes_by_ingredients`, `get_recipe`, `get_pantry_items`, `add_to_pantry`) are available to **any** HA-configured Conversation Agent (OpenAI / Anthropic / Google / Ollama / Voice Preview) — no BYOK needed if you already have an HA LLM agent.
- **Mealie import wizard**: one-click migration during setup, offered only when the Mealie integration is set up in Home Assistant (24-hour rollback).
- **Smart pantry recommendations**, surfaced via Repairs when called.
- **Assist voice intents** — `what's for dinner tonight`, `what's in my pantry`, `add to shopping list`, `add {item} to the fridge / freezer / pantry` (location optional, defaults to pantry), cooking-mode controls (en / nl / de / fr / es).
- **Graceful access errors**: a 403 from the API surfaces as a Repairs issue saying the feature isn't available for your account (with a link to support) instead of a stack trace.
- **Live push updates** via Socket.IO (no polling).
- **MCP server** — Culiplan tools also reachable via `mcp.culiplan.com` for HA's built-in MCP client. See [docs/integrations/home-assistant-paths.md](https://github.com/culiplan/Flavorplan/blob/master/docs/integrations/home-assistant-paths.md).

## Known limitations

- **HA Core catalog listing** — Phase 4. We're aiming for HACS first; HA Core submission depends on the upstream `pytest_homeassistant_custom_component` test-fixture fix (the only Silver rule still `todo` in `quality_scale.yaml`).
- **Brands logo in HA integration picker** — assets are prepared; the PR to `home-assistant/brands` ships at the same time as HACS submission.

---

## Contributing

Pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

This integration is not affiliated with the Home Assistant project.
