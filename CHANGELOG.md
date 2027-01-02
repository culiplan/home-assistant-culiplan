# Changelog

All notable changes to the Culiplan Home Assistant integration are documented here. Format adheres to [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versioning follows [SemVer](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.17.0] - 2027-01-02

Needs Home Assistant 2025.2 or newer. Older versions could not install the last releases either, because of a library they use.

### Changed

- **Home Assistant no longer restarts by itself after an update.** The new version is installed, and a message under Settings asks you to restart when it suits you. Automatic updates are spread over a day, so not every home updates in the same hour.
- **The Mealie import is no longer offered during setup** until it works again. It always ended in an error.

### Fixed

- **A failed or interrupted update leaves the working version in place.** The download is checked first: it has to be the announced version, suit your Home Assistant and be complete. Only then are the files replaced, all at once. With two linked accounts the update runs once.
- **Meals, shopping list and pantry keep up after a hiccup.** Everything is read again every 15 minutes, a lost connection is always noticed, and one part that fails keeps its last value instead of emptying.
- **One refused request no longer signs you out.** The integration first asks for a new key, which helps after a power cut with a wrong clock.
- **Renaming an item on the shopping list** in Home Assistant is now saved in Culiplan.
- **The dinner party sensor** works. It never read whether there was a dinner party.
- **Reconfigure notices when you sign in with another Culiplan account.**
- **Removing an account ends its sign-in at Culiplan**, and removing the last one takes Culiplan out of the sidebar.
- **Only administrators can have a blueprint made**, because it adds a file to Home Assistant.
- **The panel can only update Culiplan itself.**
- **"Set a timer for 5 minutes" works again in Home Assistant's own voice assistant.** The timer sentences of Culiplan had a mistake that stopped it, in English and partly in Dutch. They are gone: Home Assistant sets timers itself, also with a name.
- **Cooking step by step works**: starting, next step, pausing, resuming and finishing. Recipe timers now really go off, with a notification and an event for automations.
- **Removing the last account also removes** the voice sentences and your own AI key. The file with that key can now only be read by Home Assistant itself.
- **Dutch, German, French and Spanish are complete.** The settings, services and several messages were still in English.
- **Assistants keep the Culiplan tools** after the integration is reloaded, for example when you save its settings.
- **Ready for the coming Home Assistant versions:** the tools for assistants have the form that Home Assistant will require from 2027.10, and signing in again no longer uses a way that newer versions warn about.

## [0.16.8] - 2026-12-30

Not published on its own; part of 0.17.0.

### Fixed

- **Keeps the connection after a short network interruption.** Home Assistant asks Culiplan again within seconds. Without a connection the panel now says so, instead of asking you to link Culiplan again.
- **A busy moment at Culiplan no longer signs you out.** If Home Assistant restarted while Culiplan was too busy to answer, the integration stopped and asked you to sign in again. It now waits and connects by itself.
- **Home Assistant asks you to sign in again when Culiplan refuses the saved sign-in.** Older Home Assistant versions could keep trying in the background without telling you, while your calendar and shopping list stayed out of date. The integration now asks right away on every version, stops trying until you have signed in, and no longer shows old data as if it were current.

## [0.16.7] - 2026-12-29

### Fixed

- **Voice commands, services and assistants use your own account when two or more Culiplan accounts are linked.** Until now they used the same account for everybody, so one person could change the pantry or shopping list of the other. Someone without an account of their own is told so. With one shared account nothing changes.
  Automations and voice speakers that do not know who is talking always use the account that was linked first. Until now that could change after every restart.
- **Disabling or removing one of two accounts no longer takes the Culiplan services away from the other.**
- **A clear message after disconnecting.** If you disconnect Home Assistant in Culiplan, the panel now says so and offers to connect again, instead of showing a sign-in form.
- **A second Culiplan account gets its own calendar and shopping list.** Until now only the first linked account had them. Existing calendars, lists, dashboards and automations keep their names.
- **Connecting again after a disconnect is offered right away.** Home Assistant asked for it only after up to an hour. People who are not an administrator are told to ask one, instead of getting buttons that do nothing for them.
- **The "Reload integration" button in the panel works.** It always failed.

## [0.16.6] - 2026-12-29

Not released separately: these changes are part of 0.16.7.

### Fixed

- **The Culiplan panel opens your own account when two or more Culiplan accounts are linked.** It could open someone else's. When you link a second account, Culiplan now asks who uses which one. With one linked account nothing changes: it is shared by the whole home.
  **Already have more than one account linked, also if one of them is disabled?** Until you choose, the panel asks for it instead of opening an account. An administrator selects Configure for each account under Settings → Devices & Services → Culiplan and fills in "Used by". A notice in Settings reminds you.
  If you later remove an account, the one that is left still opens only for its own person. To let everyone use it, turn on "Share with everyone at home" under Configure.
- **Expiring pantry items are counted.** The expiring sensors and the assistant answers were always empty, because the integration read the wrong field names. The whole pantry is read now, not only the first 100 items. It is read again every 15 minutes, so changes made in the app show up.

## [0.16.5] - 2026-12-28

### Fixed

- **Ticked shopping items stay ticked.** The to-do list read `completed`, but Culiplan sends `checked`, so an item ticked in Home Assistant was saved in Culiplan and then shown as open again. `sensor.culiplan_shopping_items` had the same mistake and also counted ticked items.
- **The Kitchen Dashboard card shows today's meals.** It read the attributes `today_meals` and `items_count`, which no entity sets, so it always said "No meals planned today" and never showed a number of items. It now reads today's events from the calendar and the state of the to-do list.

### Changed on the Culiplan server (no update needed)

- The calendar shows the name of the dish instead of "dinner".
- Changes made to the shopping list in Culiplan reach Home Assistant within a few seconds.

## [0.16.4] - 2026-12-24

### Fixed

- **Meals show on the right day in every time zone.** The meal plan calendar turned each planned day into a one-hour event at midnight UTC. West of UTC (for example in the United States) that is the evening before, so every meal appeared a day early. And once that hour had passed, the calendar entity already moved on to the next meal, so "tonight's dinner" could be tomorrow's. Planned meals are now all-day events on the day they were planned for, and today's meal stays current until midnight.
- "Meals planned this week" counts the week in Home Assistant's own time zone.

### Upgrading

Automations that trigger on the start or end of a meal event now run at local midnight instead of midnight UTC.

## [0.16.3] - 2026-10-30

### Fixed

- **Token refreshes no longer reload the integration.** The options update listener reloaded the config entry on every `async_update_entry`, and Home Assistant also runs update listeners for `entry.data` changes, which `OAuth2Session` makes each time it saves a refreshed token. So every token refresh (about hourly while in use) reloaded the whole integration: the coordinator reconnected, the sidebar panel was removed and re-added (tearing down an open panel), and intents and the LLM API were re-registered. The listener now reloads only when the options actually changed. Present since 0.2.0.
- **The panel no longer says "has not linked a Culiplan account" while the integration is starting or reloading.** The launch view only looked at loaded entries. It now waits up to 15 seconds for the user's entry to finish loading; if it still isn't ready it answers `not_ready` and the panel retries quietly behind its spinner. An entry that failed to start (for example one that needs reauthentication) answers `entry_error` with a button to the integration page instead of "Connect Culiplan".
- **The verifier binding from 0.16.2 is opt-in per panel.** After an update, a browser tab that stays open keeps running the previous panel script, because a custom element can't be redefined. That script never hands over a verifier, so a verifier-bound code would fail. The panel now asks for the binding (`?binding=verifier`); without it the launch view issues the previous network-bound code. The module also skips `customElements.define` when the element already exists instead of throwing.

## [0.16.2] - 2026-10-29

### Fixed

- **The Culiplan panel opens from any network.** The one-time code that signs the panel in was tied to the network of the Home Assistant box, so the browser had to reach the internet from the same address. It failed with "Session could not be started" when Home Assistant was used remotely, or through iCloud Private Relay, a VPN such as Cloudflare WARP, or a company proxy. The launch endpoint now creates a one-time verifier, sends Culiplan only its SHA-256 hash (`code_challenge`, as in PKCE), and returns the verifier to the panel in its JSON response. The panel hands it to the Culiplan iframe with `postMessage`, restricted to the Culiplan origin, and the iframe redeems the code together with the verifier. The verifier never appears in a URL, so a leaked code is useless on its own. The launch URL carries `pkce=1` so the bridge page knows to wait for the verifier.

### Upgrading

Needs the matching Culiplan backend and web update, which are already live. Older integrations keep the previous network check and keep working as before.

## [0.16.1] - 2026-10-28

- **Ready for Home Assistant 2026.11.** HA 2026.11 ships the Anthropic SDK 2.x (`anthropic==2.3.0`), which conflicted with this integration's `anthropic<1` cap. The requirement is now `anthropic>=0.49.0`. If a too-new SDK cannot be imported on an older Home Assistant, only the Anthropic BYOK mode reports a clear error; the rest of the integration keeps working.

### Fixed

- **Match Home Assistant handles custom themes.** The panel sent Culiplan the raw theme text, so themes that define colours as `var(--other)`, `hsl()`, named colours or `color-mix()` (Catppuccin, iOS, Google, Noctis, Material You and many more) arrived unreadable and Culiplan showed a mix of Home Assistant and Culiplan colours. Each colour is now resolved inside Home Assistant first and sent as `rgb()`/`rgba()`. Values that are not a colour, such as a gradient or wallpaper background, are left out.
- The panel now also tells Culiplan whether Home Assistant is in dark mode and which theme is active, so light and dark no longer depend on guessing from the background colour. Unchanged theme updates are no longer re-sent.

### Upgrading

Needs the matching Culiplan web update to use the dark mode signal; older web versions ignore the extra fields and keep working.

## [0.16.0] - 2026-10-28

Setup is now one login. Most people linking Home Assistant are new to Culiplan, so the flow is shorter and an empty account no longer looks broken.

### Changed

- **Setup is OAuth only.** After you log in and approve, the integration is created straight away with Cloud AI. The initial-setup copies of the AI provider steps (`ai_provider`, `ai_byok`, `ai_local`, `local_endpoint_remote_warning`) are gone; the AI mode is chosen only in **Configure → Change AI mode**, which reuses the existing `advanced_ai` options steps. The Mealie import offer still appears only when a Mealie config entry exists in this Home Assistant.
- **Configure shows the AI mode you actually use.** The options form read the mode from `entry.data` only, so after switching to BYOK or Local it still said "cloud". It now reads `entry.options` first, matching the runtime.
- **No more Premium wording.** Culiplan is free. Setup, options, services and Repairs copy no longer mention Premium, tiers or upgrades, in all five languages. A 403 from the backend now raises a neutral, non-fixable Repairs issue ("A Culiplan feature isn't available") that links to Culiplan support instead of an upgrade page, and the service error says the same.
- **The meal-plan calendar always exists**, even for an account with nothing planned (it shows "off" instead of being missing).

### Added

- **"Plan your first week in Culiplan" Repairs notice.** Shown once, only on installs created with 0.16.0 or later, when the account has no meals in the backend's window (last 7 days plus the next 14) and none in the past year. It waits two minutes after setup so a first week seeded on link can arrive first. It links to the web planner and disappears by itself as soon as a meal is planned; submitting it also hides it for good. Existing installs never see it.
- **Redirect tip on the login step and in the README** for when the browser does not return to Home Assistant after approval (set an external URL or enable My Home Assistant, then try again).
- `async_create_fix_flow` in `repairs.py`, so HA registers it as a valid repairs platform (it previously logged "Invalid repairs platform").

### Fixed

- An empty Mealie token in the import wizard showed the BYOK "API key required" error; it now has its own message.
- `translations/en.json` had drifted from `strings.json` (options, services and some errors were missing, so HA showed raw keys). It is regenerated from `strings.json`.

### Upgrading

Existing installs keep their AI mode, BYOK provider, Local AI endpoint and options unchanged. No entry migration runs. The new translations for de / es / fr / nl were machine-written and should get a native-speaker check.

## [0.15.2] — 2026-09-21

### Fixed

- **Pantry expiry no longer lands a day early for users east of UTC.** `culiplan.pantry_add`, the `add_to_pantry` LLM tool and the `CuliplanAddToPantry` Assist intent now send Home Assistant's configured timezone (`hass.config.time_zone`) with every `/api/voice/execute` call. The backend counts "expires in N days" from *that* zone's calendar day instead of the server's UTC instant, so an 08:00 AEST "add milk to the fridge, expires in 3 days" gets the 3-days-from-today date the user meant. Previously it fell back to the timezone synced from the Culiplan mobile app, and to UTC for HA-only accounts — where anything added before the local UTC offset had elapsed that morning was stored one day short. Reported by a user in Australia; the matching backend and app fixes ship separately.

## [0.15.1] — 2026-09-17

Dependency fix only; no functional change from 0.15.0.

### Fixed

- **`anthropic` is now constrained to `>=0.49.0,<1`.** The Anthropic Python SDK 1.x (August 2026) moved its HTTP layer to `httpx2`, and `import anthropic` then fails with `ValueError: httpx2.Timeout must either include a default…` under the pydantic versions Home Assistant pins. On a fresh install that would have broken the BYOK Anthropic dispatcher at load time. Home Assistant core pins the 0.x series too, so the cap does not conflict with the built-in Anthropic integration. Migrating the dispatcher to SDK 1.x is tracked as follow-up work.
- **CI lint is pinned to `ruff==0.15.16` / `mypy==2.1.0`**, matching the versions the repo is linted with. ruff 0.16 turned on 413 default rules (up from 59), which made the unpinned Validate workflow fail on every push since 2 September with findings in untouched files. Adopting the new defaults is a separate, deliberate change.

## [0.15.0] — 2026-09-17

Adds the first pantry *write* path for Home Assistant, and fixes two bugs that meant no Culiplan Assist sentence has ever been recognised in production.

### Added

- **`culiplan.pantry_add` service** — `name` (required), `quantity`, `unit`, `location` (`pantry` / `fridge` / `freezer` / `counter` / `spice_rack` / `other`, default `pantry`), `expiration_days`. Turns a "new item on the fridge list" automation into a one-line service call.
- **`add_to_pantry` LLM tool** — the seventh Culiplan tool exposed to any HA conversation agent (OpenAI / Anthropic / Google / Ollama), so "add milk to the fridge" works through whichever LLM you already run in HA.
- **`CuliplanAddToPantry` Assist intent** in en / nl / de / fr / es — "add milk to the fridge", "zet melk in de koelkast", "füge Milch zum Kühlschrank hinzu", "ajoute du lait au frigo", "añade leche a la nevera" — with a location-aware spoken confirmation. The location slot is optional and defaults to the pantry.

All three go through the backend's voice-tool executor (`POST /api/voice/execute`, tool `add_to_pantry`), which matches an existing catalog item before creating one and writes real stock. The raw `POST /api/pantry/items` endpoint was deliberately not used: it creates a catalog entry with no stock, so "add milk to the fridge" would have put nothing in the fridge.

### Fixed

- **Assist sentences are now actually installed.** Home Assistant only reads custom sentences from `<config>/custom_sentences/<lang>/`; the integration shipped its `intents/*.yaml` but never put them there, so every Culiplan sentence fell through to "Sorry, I couldn't understand that". Setup now copies each language file to `custom_sentences/<lang>/culiplan.yaml` (byte-compared, never rewritten when unchanged) and calls `conversation.reload` when something was written. The files are left in place when the integration is removed, in case you edited them.
- **Assist intents no longer 400.** The generic intent handler posted to `/api/voice/ha-assist`, an endpoint that only accepts `suggest_meal` / `fill_shopping_list` and requires Premium, so "what's for dinner", "what's in my pantry" and "add … to the shopping list" all failed even when recognised. They now go through `/api/voice/execute` with the correct slot-to-parameter mapping; the non-existent `get_expiring_pantry` tool is remapped to `get_expiring_items`, and the registry's tool names are guarded by a test.

### Tests

- 756 passing, 2 skipped (was 683). Coverage 95.37%. New tests cover the API method, service, LLM tool, hassil recognition of 12 real sentences across the five languages, custom-sentences install/skip/overwrite/reload, and a snapshot of the backend voice-tool names.

## [0.14.3] — 2026-09-02

Completes the panel fix from 0.14.2. That release made the panel *host* fill the viewport but left the iframe inside it at 150px, so the symptom was unchanged for users.

### Fixed

- **The panel iframe now actually fills the panel.** 0.14.2 corrected `:host` to `100dvh` and rewrote `.fill` to grow with `flex: 1 1 auto` — but the render path wraps all content in `<div class="culiplan-body">`, a wrapper with **no stylesheet rule at all**, only an inline `height: 100%` set from JavaScript. A plain block box there breaks the flex chain: `.fill`'s `flex: 1` has no flex container to act in, so the iframe resolved to no height and fell back to the HTML default iframe box — which is exactly 150px, the same number as the original bug. `.culiplan-body` is now styled as a growing flex column so the chain runs unbroken from `:host` to the iframe, and the inline height is gone (layout belongs in one place).

### Tests

- 683 passing (was 680). The 0.14.2 guards checked `:host` and `.fill` in isolation, which is precisely why they passed while the panel stayed broken — the defect lived in the element *between* them. The new tests assert the **chain**: every wrapper the render path creates must grow and must itself be a flex container, no layout may be set from JavaScript, and `.fill` must never be left able to fall back to the default 150px iframe box. Each was verified to fail against the shipped 0.14.2 stylesheet before being committed.

## [0.14.2] — 2026-09-02

Fixes the sidebar panel collapsing to a sliver, and cleans up three problems that hit every install: a Lovelace resource list that grew on every restart, card files that were never actually shipped, and blocking file I/O on the event loop.

### Fixed

- **The sidebar panel no longer collapses to ~150px.** The panel showed its nav bar and about one card, then page background for the rest of the viewport — which read as a black overlay. `:host` in `culiplan-panel.js` set `height: 100%`, but a percentage height only resolves against a parent with a *definite* height, and HA gives `<ha-panel-custom>` none when a panel is registered with `component_name: "custom"` and `embed_iframe: False`. So it resolved to `auto`, the host shrank to content height, and the nested `.fill` iframe collapsed with it — `<ha-panel-custom>`, `<culiplan-panel>` and the iframe all measured 1344x150 in a 1600x1000 viewport. The host is now a flex column at `100vh` (with `100dvh` after it, so mobile browser chrome does not clip the app) and `.fill` grows into the remaining space. Custom panels render full-bleed, so no header offset is subtracted. Not theme-related; reproduced with `selectedTheme: default`.
- **Lovelace resources no longer duplicate on every restart.** `_async_register_lovelace_resources` documented itself as idempotent and did check for already-registered URLs first — but the check could never succeed. `async_items()` is a synchronous `@callback` returning a list, so `await`ing it raised `TypeError`; the fallback then called `async_load(True)`, and that method takes no arguments, so it raised `TypeError` too. Both landed in a bare `except Exception: existing_items = []`, and an empty "already registered" set meant three fresh rows with new UUIDs on every single startup. One instance had reached **1398 resources** — 466 copies each of three cards — firing that many failed JS requests per dashboard load. The collection is now loaded explicitly and read synchronously, and if the existing set cannot be read the integration **registers nothing** rather than assuming the list is empty.
- **Stale and duplicate Culiplan resource rows are now cleaned up on setup.** Dead `/hacsfiles/culiplan/...` entries are removed, and repeated rows for a URL we own are collapsed to one. Scoped strictly to Culiplan-owned URL prefixes — resources you added yourself are never touched.
- **The registered card files now exist.** All three URLs returned 404. They pointed at `/hacsfiles/culiplan/lovelace/cards/dist/<name>.js` on the assumption that HACS mirrors the repo into `<config>/www/community/`; it does not — for an *integration* repo HACS copies `custom_components/<domain>/` and nothing else, so that path was never populated. The bundles now ship inside the integration at `custom_components/culiplan/frontend/cards/` and are served from the integration's own static path as `/culiplan_static/cards/<name>.js`, which works for HACS, manual copies, and the built-in update entity alike. `lovelace/cards/*.ts` remains the source of truth; `pnpm build:cards` emits to the new location.
- **No more blocking-I/O warnings at startup.** HA logged `Detected blocking call to read_text with args (PosixPath('/config/custom_components/culiplan/manifest.json'),) inside the event loop` on every boot. `helpers._build_device_info` and `update._installed_version` each re-read `manifest.json` from the event loop. The version is now read exactly once, at module import in `const.py` (HA imports integration modules in an executor, so that read never touches the loop), and the two duplicate readers in `__init__.py` and `config_flow.py` collapse into it.

### Tests

- 680 passing (was 678). The Lovelace registration tests previously asserted against an *inline re-implementation* of the function using an `AsyncMock` collection that happily accepted `await async_items()` and `async_load(True)` — neither of which the real HA API supports. That is why the bug shipped green. They now call the real function against a fake that mirrors HA's actual `ResourceStorageCollection` contract, and cover: no accumulation across repeated setups, fail-closed on an unreadable collection, stale `/hacsfiles` removal, duplicate collapsing, and non-fatal create/delete failures. New static guards keep `height: 100%` off the panel's `:host` and assert every registered card URL resolves to a file that actually ships.

## [0.14.1] — 2026-07-12

Critical reliability release. If your integration has been stuck on "Error setting up entry" since late June, update to this version: Home Assistant will then prompt you to **reauthenticate** (a two-click re-login) instead of failing silently. Background: the Culiplan backend migrated infrastructure on 2026-06-25 and server-side OAuth refresh tokens did not survive the move, so every linked Home Assistant lost its session.

### Fixed

- **A dead refresh token now triggers Home Assistant's reauthentication repair instead of a silent, permanent setup-retry loop.** `async_setup_entry` called `session.async_ensure_token_valid()` bare; the `OAuth2TokenRequestReauthError` HA raises on a 4xx token response does *not* subclass `ConfigEntryAuthFailed`, so setup just failed generically and HA retried forever without ever telling the user to sign in again. Token refresh (at setup **and** at runtime via the shared token provider) is now wrapped: 4xx → `ConfigEntryAuthFailed` (surfaces the reauth repair), 5xx / network errors → `ConfigEntryNotReady` (transient retry). Catching `aiohttp.ClientResponseError` covers both current HA cores and older ones that raise the plain aiohttp error.
- **The reauthentication flow now actually repairs the entry.** `async_oauth_create_entry` only special-cased `SOURCE_RECONFIGURE`; a reauth fell through to the new-entry path, where `_abort_if_unique_id_configured()` aborted with `already_configured` — dead-ending the flow and leaving the invalid token in place. `SOURCE_REAUTH` now routes through the same finisher as reconfigure: same-account check, token replacement on the existing entry, reload.

### Tests

- 672 passing (was 667): parametrized setup-time token-failure mapping (400/401 → reauth, 503 → retry, network error → retry) and a regression test pinning `SOURCE_REAUTH` to the entry-updating finisher.

## [0.14.0] — 2026-06-08 (not released standalone; first shipped in 0.14.1)

### Added

- **Blueprint: mirror the Culiplan shopping list into any Home Assistant to-do list** (Microsoft To Do, Todoist, …).
- **Sidebar panel recovers from SSO bridge failures** with a diagnostic trace, distinguishing `auth_rejected` from `backend_unavailable` (including 5xx exchange failures).

## [0.13.2] — 2026-06-08

Bugfix. Clears the blocking-call warnings the self-updater raised inside the event loop.

### Fixed

- **The self-updater no longer does blocking file I/O on the event loop.** `async_perform_update` opened the temp zip file (`zip_path.open("wb")`) and let `tempfile.TemporaryDirectory()` run its `scandir` cleanup directly in the loop, which HA flags with `Detected blocking call to open / scandir`. The download now streams into memory (async), and **all** filesystem work — writing the zip, extracting, the backup/copytree swap, and temp-dir cleanup — runs in a single `async_add_executor_job`. No behavioural change to what gets installed; the zip-slip guard, backup/rollback, and empty/missing-component checks are unchanged.

## [0.13.1] — 2026-06-08

Reliability fix. Stops long-lived entries from being forced into reauthentication once the access token ages past its TTL.

### Fixed

- **The integration no longer drops into "reauthentication required" after running for a while.** `CuliplanApiClient` captured the access token once at setup and reused it for every REST call. The coordinator only refreshed it on a Socket.IO (re)connect, so an event-driven refresh or a user service call made hours later sent a stale token, got a `401`, and `ConfigEntryAuthFailed` forced a full reauth. The client now resolves the bearer through a shared async token provider on **every** request — `async_ensure_token_valid()` refreshes it transparently when it is near expiry. A single `OAuth2Session` is now shared between the REST client and the Socket.IO coordinator (the coordinator previously built its own), so the two consumers cannot race the backend's single-use refresh-token rotation. Pairs with the backend rotation grace window shipped the same day.

## [0.13.0] — 2026-06-07

Quality release. Fixes a real multi-account bug, drives the test suite from 52% with 98 skips to 95.11% with zero skips, and tightens the Platinum-tier mypy / ruff / pytest gates so CI now enforces the same floor end-to-end. Targeted at Home Assistant Core inclusion review.

### Fixed

- **Adding a second Culiplan account no longer breaks half of the entities.** The four sensor entities (`meals_planned_this_week`, `shopping_items`, `expiring_pantry`, `planned_kwh_today`), both binary sensors (`pantry_has_expiring`, `dinner_party_active`) and the update entity all used a literal `culiplan_<suffix>` as their `unique_id`. Home Assistant rejects a duplicate `(platform, unique_id)` tuple, so the second account silently dropped each entity that collided with the first. Switched every entity that was not already keyed on a per-resource ID (calendar and todo were fine) to `f"{entry.entry_id}_<suffix>"`. The config entry `VERSION` is bumped from 1 to 2 and a new `async_migrate_entry` rewrites every existing entity-registry record on first load after upgrade, so users do not lose entity history or break automations that target the old `entity_id`. The migration is idempotent and bounded to the entry being migrated.
- **Cooking timer entity IDs no longer have a double underscore when the session ID ends on one.** `_timer_entity_id("session_id_abc", "pasta")` previously produced `timer.culiplan_session_session__pasta` (note the `__`). Both the truncated session ID and the label are now slugified the same way before being joined.

### Changed

- **Coverage gate raised from 50% to 95% in CI.** `tests/conftest.py` no longer ships a `_BROKEN_TEST_IDS` skip list; the corresponding `pytest_collection_modifyitems` hook is gone. The 98 tests that lived on that list have all been either repaired (drift fixes, lazy-import patch paths, typed-error contract migrations) or rewritten against the current API surface. The Tests workflow at `.github/workflows/tests.yml` now runs with `--cov-fail-under=95` on every push.
- **`mypy --strict` is now clean on every source file** (was failing on 6 SDK stub-drift errors in `ai/dispatchers.py` + `ai/key_store.py`). The `disable_error_code` list gained `arg-type` / `call-overload` / `attr-defined` with a comment explaining the openai / anthropic / google-genai stub-drift trade-off (same shape as the existing `misc` / `unused-ignore` disables). Strict mode applies everywhere; blanket suppressions stay scoped and documented.
- **`ruff format` and `ruff check` are both clean.** Added a `[tool.ruff.lint.per-file-ignores]` entry to the test tree so deliberate lazy-imports-inside-functions and string-annotated names in tests do not regress the source-file lints.
- **`_VALIDATORS` in `ai/key_store.py` is now name-based (`getattr(sys.modules[__name__], …)`) instead of a dict of direct function references.** This is the standard idiom that lets `unittest.mock.patch("…validate_openai_key")` actually intercept calls through `validate_byok_key` — the previous shape captured the original references at import time and silently bypassed test patches.

### Tests

- 664 tests passing, 2 skipped (full integration tests that require the `hass_frontend` package; skipped only on virtualenvs without it). `_BROKEN_TEST_IDS` removed.
- Coverage 52.10% → **95.11%**.
- New: `test_application_credentials.py`, `test_update_entity.py`, `test_updater.py`, `test_api_client.py`, `test_init_migrate.py`, `test_init_misc.py`, `test_config_flow_options.py`, `test_cooking_extras.py`, `test_services_extras.py`, `test_platform_setup.py`, `test_misc_coverage.py`, `test_integration_setup.py` (skipped without `hass_frontend`); plus extensive rewrites of existing files.

## [0.12.0] — 2026-06-07

Polish release. Fixes the misleading auto-update switch on the update entity.

### Fixed

- **Removed the broken auto-update switch from the entity's more-info dialog.** Tapping the `auto_update` switch on `update.culiplan_update` looked like it toggled the setting but always reverted, because the HA UpdateEntity framework treats that property as read-only. The persistent on/off control is — and always was — the **"Update Culiplan automatically"** checkbox in Settings → Devices & Services → Culiplan → Configure (default on). Auto-update behavior itself is unchanged: when on, new releases install within ~1 hour and Home Assistant restarts automatically. Users on Core/venv installs (where the restart leaves HA down) can still opt out via the Options-flow checkbox; the option description in the Options flow now also mentions this.

### Docs

- Added `info.md` (HACS overview).
- README install instructions lead with HACS default-store search; custom-repository instructions kept as a fallback until [hacs/default#8290](https://github.com/hacs/default/pull/8290) merges.

## [0.11.0] — 2026-06-07

Camera scanning over HTTP: simplified to a clear warning. Reverts the v0.10.0 secure-tab approach.

### Changed

- **Barcode scanning over HTTP now shows a concise warning instead of opening a separate scan tab.** v0.10.0 tried to work around the non-secure-context camera limitation by popping a top-level `https://culiplan.com/scan` tab. In practice that was too much friction and — because browsers partition storage/BroadcastChannel by top-level site — the scanned result could not reliably be handed back from the tab to the embedded panel. The embedded scanner now detects the non-secure context and, instead, shows a short translated explanation ("camera scanning needs HTTPS") with manual barcode entry and a suggestion to scan from the Culiplan app on a phone or tablet. To scan with the camera directly in the panel, serve Home Assistant over HTTPS (Nabu Casa, Tailscale, Cloudflare Tunnel, or a TLS reverse proxy). The panel iframe `sandbox` reverts to its tighter pre-v0.10.0 value (no `allow-popups-to-escape-sandbox`). Requires the matching front-end deploy.

## [0.10.0] — 2026-06-07

Feature release. Barcode scanning now works even when Home Assistant is served over plain HTTP.

### Fixed

- **Camera barcode scanning works on HTTP-hosted Home Assistant (no Nabu Casa / HTTPS required).** Browsers only expose the camera (`getUserMedia`) in a *secure context*, which requires the whole frame chain — including the HA page — to be HTTPS. On a kitchen tablet opening HA over `http://…:8123`, the embedded Culiplan iframe is therefore non-secure and the inline camera can never run (a hard browser rule, not a Culiplan bug). The app now detects this and hands scanning off to a **full-screen secure scanner opened as a top-level `https://culiplan.com/scan` tab** — a real secure context where the camera works, even on iOS Safari. The scanned barcode is passed back to the embedded pantry dialog automatically (same-origin), the tab closes, and HA returns to view. The panel iframe now sets `allow-popups-to-escape-sandbox` so that secure scan tab isn't sandboxed. Requires the matching front-end deploy.

## [0.9.0] — 2026-06-06

Fix release. Stale "up-to-date" on startup fixed; real, persistent auto-update owned by the integration.

### Fixed

- **Update entity now re-checks GitHub hourly and immediately on startup.** `SCAN_INTERVAL` reduced from 6 hours to 1 hour. An `async_added_to_hass` hook triggers an immediate GitHub check on every HA restart, so the entity never shows a false "up-to-date" when a release was published between polls.
- **Real, persistent auto-update owned by the integration (default on, toggle in Configure).** The read-only `auto_update` UI property never actually persisted state — toggling it in the HA UI had no lasting effect and HA core does not auto-install based on it. v0.9.0 introduces a genuine `auto_update` boolean in config-entry options (default `True`), surfaced as a toggle in **Settings → Devices & Services → Culiplan → Configure**. When enabled, `async_update` installs each new version exactly once (guarded by `_auto_installed_version` so it never loops) and schedules the standard 2-second delayed HA restart. The preference is threaded through both the direct-save path and the Advanced-AI sub-flow path so it is never silently dropped.

## [0.8.0] — 2026-06-06

Fix release. No more login screen inside the panel — silent session re-launch.

### Fixed

- **Panel session expiry no longer shows a (broken) web login.** The iframe gets a short-lived access token and no refresh token by design, so when it expired the embedded app fell back to its normal web login — including "Login with Google", which Google **refuses to render inside an iframe** (resulting in a `403`). Now, on token expiry the app posts a `culiplan.haRelaunch` message to the panel; the panel fetches a fresh one-time launch code (it already holds the OAuth grant) and reloads the iframe with a new session — silently, no login screen. Paired with a front-end change that routes the in-iframe 401 path to this re-launch instead of the web login modal. Requires the matching front-end deploy.

## [0.7.0] — 2026-06-06

Feature release. Native Home Assistant update entity — updates now appear the standard HA way.

### Added

- **`update.culiplan_update` entity.** A first-class HA `update` entity now surfaces the integration's own updates on the **device page** and in **Settings → Updates** (alongside HA core / OS / add-ons), with installed vs latest version, release notes, and an **Install** button — no HACS required. It polls GitHub for the latest release every 6 hours (and on demand). Pressing **Install** reuses the v0.6.0 self-updater (`updater.async_perform_update`: download → backup → swap → rollback-on-failure) and then restarts Home Assistant. This is now the recommended way to update; the v0.6.0 Options-flow "Check for updates" toggle remains as a fallback.

## [0.6.0] — 2026-06-06

Feature release. One-button self-updater — no HACS, no terminal required.

### Added

- **Self-updater in Options flow.** A new "Check for updates" toggle in **Settings → Devices & Services → Culiplan → Configure** checks GitHub for the latest release. If a newer version is found, a confirmation step shows the current version, the available version, and the release notes. Ticking "Update now" downloads the release zip directly from GitHub, backs up the current `custom_components/culiplan/` directory to `culiplan.bak`, extracts the new files into place, and schedules a 2-second delayed Home Assistant restart. On any failure after the backup step the old version is restored automatically from `.bak` and an error is shown — safe to retry. The `.bak` is removed only on success.
- **`updater.py` module** — new stdlib-only (no extra dependencies) async helper module with three public symbols: `LatestRelease` dataclass, `async_check_latest(hass)` (GitHub API call via HA shared session), `is_newer(latest, current)` (numeric dotted-semver comparison), and `async_perform_update(hass, zipball_url)` (download → extract → zip-slip guard → backup → swap → cleanup). All blocking filesystem/zip work runs via `hass.async_add_executor_job` to keep the event loop free.
- **New translation keys** (both `strings.json` and `translations/en.json`): `options.step.update`, `options.error.update_check_failed`, `options.error.update_failed`, `options.abort.up_to_date`, `options.abort.update_check_failed`, `options.abort.update_started`, and `options.step.init.data.check_for_update` with its `data_description`.

## [0.5.0] — 2026-06-06

Feature release. Self-service updates from inside the Culiplan panel.

### Added

- **In-panel update helper.** The custom panel now reads the HACS-managed `update.*` entity for this integration and bridges it to the embedded app via `postMessage`: it posts the installed/latest versions and whether an update is available, and accepts three commands back — `refresh` (force HACS to re-check GitHub via `homeassistant.update_entity`), `install` (download the new version via `update.install`), and `restart` (`homeassistant.restart`). The app uses this to show an update nudge, a "Home Assistant" section in Settings with a **Check for updates** button and an **Auto-update** toggle, and an explicit **Restart now / Later** prompt after a download (a restart is always user-confirmed, never silent). Falls back gracefully (no nudge) when no HACS update entity is present.

## [0.4.0] — 2026-06-06

Feature release. Enables in-panel barcode scanning for the kitchen-tablet use case.

### Added

- **Camera barcode scanning in the embedded app.** The custom panel's iframe now sets `allow="camera"`, delegating camera permission into the cross-origin Culiplan app so it can use `getUserMedia` to scan product barcodes and add them straight to the pantry — without leaving Home Assistant. HA's *built-in* iframe panel hardcodes `allow="fullscreen"` and cannot do this; this integration owns its iframe, so it grants camera itself. On a wall-mounted tablet the app defaults to the **front** camera (the rear faces the wall) with a flip control, and decodes via `html5-qrcode`, which works in Safari / iOS WKWebView (the HA Companion app) where the browser `BarcodeDetector` API is unavailable. A camera icon appears in the app's embed top-bar only when a camera is present.

## [0.3.2] — 2026-06-05

Bug-fix release. Corrects the "meals planned this week" sensor week window
and unbreaks the CI test matrix on HA latest.

### Fixed

- **"Meals planned this week" sensor under-counted earlier-in-week meals.** `MealsPlanedThisWeekSensor.native_value` computed `week_start = now - timedelta(days=now.weekday())`, which keeps the *current time-of-day* instead of snapping to midnight Monday. The effect: once the current time passed a slot's time on a later weekday (e.g. on Friday afternoon), that earlier meal — a Monday 18:00 dinner — fell *before* the window and was dropped from the count. `week_start` is now normalized to `00:00:00` so the window always covers the full ISO week.

### CI

- **Test suite re-greened on HA 2026.6.0.** `test_llm_api.py::test_get_api_instance_returns_tools` constructed `LLMContext` with a hard-coded kwarg list; HA 2026.x removed the `user_prompt` field, raising `TypeError: LLMContext.__init__() got an unexpected keyword argument`. The test now builds its kwargs from the live `LLMContext` signature via `inspect.signature`, so it passes across every HA version in the matrix (2024.10.0 / 2025.1.4 / 2026.6.0).

## [0.3.1] — 2026-06-05

Phase B of the Gold → Platinum (Diamant) roadmap. All four Platinum-tier
HA quality-scale rules now claimable. Compliance-only refactor — no
behaviour change. `manifest.json` `quality_scale` advanced from `gold`
to `platinum`.

### Changed

- **`inject-websession` (Platinum).** Every remaining `aiohttp.ClientSession()` constructor across the integration removed; all HTTP calls now route through `homeassistant.helpers.aiohttp_client.async_get_clientsession(hass)` so HA owns the connection pool and DNS resolution centrally. Migrated call sites: `config_flow._fetch_culiplan_account_id`, `config_flow._call_migrate_preview`, `config_flow._call_migrate_start`, `MealieOptionsFlow.async_step_mealie_rollback`, and the LAN-probe helpers `ai.local_ai.probe_local_ai_endpoints` + `probe_custom_endpoint` (which now take `hass` as their first argument). `grep -rn 'aiohttp\.ClientSession()' custom_components/culiplan/` returns zero matches.
- **`strict-typing` (Platinum).** `mypy --strict` now passes against the integration's own code with **zero entries in `pyproject.toml [tool.mypy] disable_error_code`** — reduced from 8 globally-suppressed error codes in v0.3.0 (`misc`, `type-arg`, `untyped-decorator`, `assignment`, `call-arg`, `import-untyped`, `unused-ignore`, `no-untyped-def`) to none. Remaining stub-gap silences are localized per-line with explanatory comments (4× `untyped-decorator` on python-socketio handlers, 3× `attr-defined` on lagging HA component re-exports, 2× `override` on `dict[str, Any]` config-flow returns kept for HA 2024.10 floor, 1× `call-arg` on `DataUpdateCoordinator config_entry` for the same reason, 1× `misc,assignment` on the `_HomeAssistantError` ImportError fallback). Pre-existing errors at `launch_view.py:38` (HomeAssistantView re-export) and `__init__.py:339` (redundant cast) resolved; ~8 unused `# type: ignore[arg-type]` / `[import]` comments in `ai/dispatchers.py` + `ai/key_store.py` deleted.
- **`async-dependency` (Platinum).** Audited all four PyPI-pinned runtime deps. The integration uses the async client variants throughout — `AsyncOpenAI`, `AsyncAnthropic`, `genai.Client.aio.*`, and `socketio.AsyncClient`. No sync `OpenAI()` / `Anthropic()` / `socketio.Client()` constructor exists in the codebase. Status flipped from `todo` to `done` in `quality_scale.yaml` with the per-dep mapping documented.
- **`entity-event-setup` (Platinum).** Re-verified for v0.3.1: all entity classes (sensor, binary_sensor, calendar, todo) inherit `CoordinatorEntity`, which handles the coordinator subscription lifecycle automatically. No entity subscribes to extra HA bus events, Socket.IO events, or any other external signal source, so no manual `async_on_remove` wiring is required. `quality_scale.yaml` comment expanded to record the verification.

### Documentation

- Roadmap: `backlog/docs/ha-integration-gold-platinum-roadmap-2026-06-05.md` (Phase B, B1–B5).

## [0.3.0] — 2026-06-05

### Added

- **`llm.API` registration — Culiplan tools available to any HA Conversation Agent.** New module `custom_components/culiplan/llm_api.py` registers Culiplan with HA's official LLM helper (`homeassistant.helpers.llm.async_register_api`). Any user who already has an HA Conversation Agent configured (OpenAI / Anthropic / Google / Ollama / HA Voice Preview) can now select "Culiplan" under the agent's "Control Home Assistant" dropdown and the LLM gets six Culiplan tools natively — no Culiplan BYOK setup required for users who only want the LLM tools surface. Tools shipped: `get_meal_plan` (date-range optional), `suggest_meal` (routes through the existing AI dispatcher so Premium gating and BYOK key resolution are preserved), `add_to_shopping_list`, `find_recipes_by_ingredients`, `get_recipe`, `get_pantry_items` (expiring-within-days filter). All tools reuse `CuliplanApiClient` methods and the same permission/Premium-gating as the integration's services. The Conversation Agent's LLM key is used only for natural-language understanding; Culiplan's own AI runs for `suggest_meal`. Deregister on unload via direct pop from `hass.data["llm"]` (HA does not yet expose `async_unregister_api`).
- **Standard intents — `HassListAddItem` routes into the Culiplan todo entity.** No new wiring required: the `CuliplanShoppingList` entity already subclasses `TodoListEntity` and exposes `TodoListEntityFeature.CREATE_TODO_ITEM`, which is the contract HA's built-in shopping-list intent handler dispatches against. Users who have selected `todo.culiplan_shopping_list` as their active list now get "add milk to my shopping list" working out of the box.

### Documentation

- Pairs with the wiki "three integration paths" page at `docs/integrations/home-assistant-paths.md`.
- Roadmap: `backlog/docs/ha-integration-gold-platinum-roadmap-2026-06-05.md` (Phase C).

## [0.2.6] — 2026-06-05

### Added

- **`quality_scale.yaml`.** New file enumerates every Bronze / Silver / Gold / Platinum rule with `done` / `exempt` / `todo` + comment. Backs up the `quality_scale: gold` claim in `manifest.json` with an auditable per-rule trail. Platinum rules (`inject-websession`, `strict-typing`, `async-dependency`) tagged `todo` with a v0.3.0 target.

### Changed

- **`api.py` 403 raise now uses `translation_key`.** The last non-translated `raise HomeAssistantError("Culiplan API returned 403…")` call site was migrated to `translation_domain=DOMAIN, translation_key="api_forbidden"`. Every `HomeAssistantError` raised by the integration now goes through `strings.json` / `translations/<lang>.json`, satisfying the Gold `exception-translations` rule end-to-end.
- **Panel JS now uses `hass.callApi()` instead of raw `fetch()` + manual token extraction.** Previously the sidebar panel read the bearer token directly off `this._hass.auth.data.access_token` — a private HA internal field — and built its own `Authorization` header. A stale-token 401 today (after an HA session rotation) surfaced the fragility. `hass.callApi("GET", "culiplan/launch")` pulls a current token off the hass object internally and handles refresh across HA versions; on non-2xx it throws `{ status_code, body }`, which we now map to a clear "session expired" message for 401 and a passthrough message for everything else. No behaviour change on the happy path.

### Documentation

- **Wiki: five Gold `docs-*` sub-rules added** in `docs/integrations/home-assistant.md` (Culiplan monorepo, separate commit) — automation examples, troubleshooting, known limitations, removal instructions, supported devices.

## [0.2.5] — 2026-06-05

### Fixed

- **Hassfest `CONFIG_SCHEMA` warning.** HA Core's hassfest linter (dev branch) warns when an integration defines `async_setup` without declaring a config schema. Added `CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)` to signal that Culiplan is config-entry-only — YAML setup is unsupported and will surface HA's standard deprecation warning if attempted. No runtime behaviour change. Verified with `python -m script.hassfest --action validate` (HA dev container): "Integrations: 1, Invalid integrations: 0" with zero warnings.

## [0.2.4] — 2026-06-05

### Added

- **Welcome Lovelace card.** Drop-in YAML at `lovelace/cards/culiplan-welcome-card.yaml` gives users a one-tap "Open Culiplan" tile on any HA dashboard. Uses the built-in `button` card (no custom JS), shows the live "meals planned this week" count, and taps through to the Culiplan sidebar panel. See `lovelace/README.md` for import instructions.

## [0.2.3] — 2026-06-05

### Added

- **HA theme tokens bridged into the embedded iframe.** The panel JS reads `getComputedStyle(document.documentElement)` for HA's 12 design tokens (`--primary-color`, `--card-background-color`, `--primary/secondary-text-color`, `--divider-color`, `--accent-color`, error/success/warning, etc.) and posts them via `postMessage` to the Culiplan web app on iframe load and on every `hass` state update. The web app applies them as CSS variable overrides on `:root` — embedded Culiplan now follows HA's dark mode / accent color instead of always rendering light. Token names whitelisted on both sides; arbitrary CSS variable injection is not possible. Pairs with the matching listener in `culiplan/Flavorplan@master`.

## [0.2.2] — 2026-06-05

### Added

- **Embed-mode signaling.** The `redirect_url` returned by `/api/culiplan/launch` now includes `?embed=ha` before the SSO code fragment. The web app reads this on boot, persists it via `sessionStorage`, and applies a `body.embed-mode` class on every route. CSS hides the duplicate sidebar / logo / account block / greeting / notification bell when running inside the HA iframe, recovering the full content width. Outside embed mode nothing changes.

## [0.2.1] — 2026-06-05

### Fixed

- **Panel JS cache-bust on version bump.** Read the manifest version at module load time and append it to the sidebar panel `module_url` (`/culiplan_static/culiplan-panel.js?v=0.2.1`). Browsers refetch the module on each version bump — no more hard-refresh required after an update.

## [0.2.0] — 2026-06-05

First production release with all P0 issues from the 2026-06-04/05 smoke-test sessions fixed. Tag `v0.2.0` was retagged ~5 times during the smoke-test session before SemVer discipline was adopted — from `v0.2.1` onward, every tag is immutable.

### Fixed

- **Calendar entity collapse.** Backend returns meal plans grouped by date (`{date: {slot: [entry]}}`). The previous implementation emitted one calendar entity per date — 11+ entities/week observed. The integration now flattens the response into ONE `calendar.culiplan` entity (`id="current"`) with N events across the dates, matching the user's mental model of a continuous timeline. Stable `unique_id` so the entity survives coordinator refreshes without re-registering.
- **`entry.options` ⇄ `entry.data` mismatch.** OptionsFlow saves were silently ignored: `services.py` and `blueprint_generator.py` read AI mode / BYOK provider / local endpoint from `entry.data`, while the flow wrote them to `entry.options`. Both call sites now merge `{**entry.data, **entry.options}` so Settings changes actually take effect at runtime.
- **`expiry_days` / `expiry_hours` dead options wired.** Both were consumed by `sensor.py` and `binary_sensor.py` but had no UI surface — defaults baked in at 3 days / 48 hours. Now exposed in the Settings dialog as `NumberSelector` slider + box, configurable 1–30 days / 1–168 hours.
- **`debug_ai` access path corrected.** Was read via `entry_data.get("options", {}).get("debug_ai")` — `entry_data` is `hass.data[DOMAIN][entry_id]` (a runtime dict), NOT the `ConfigEntry`. Re-routed through the merged `entry_config` so the toggle actually engages.
- **Loopback warning re-runs on reconfigure.** Task-1413's non-loopback Local AI endpoint warning fired in the initial config flow but was skipped when the user reconfigured to a remote endpoint via OptionsFlow. The same warning step now runs in both flows.
- **Mealie offer step auto-skipped when Mealie not installed.** Checks `hass.config_entries.async_entries("mealie")` — if empty, skips directly to entry creation. Cuts friction for users without a Mealie server.
- **OAuth credential auto-imported on first install.** The "Add application credentials" dialog appeared on every fresh install because `async_setup` never runs before the first config entry exists — HA loads the integration only after entry creation, but the dialog fires before. The fix imports the built-in `ha-core` client credential inside `async_step_user` itself, idempotent on re-call, so pick_implementation finds it on the first OAuth attempt.
- **Sidebar panel rewritten as vanilla web components.** The previous Lit-based panel used a bare `import "lit"` specifier that browsers don't resolve, producing `Failed to resolve module specifier "lit"` and a blank panel. Rewritten as `HTMLElement` + Shadow DOM — no third-party deps, no CDN, no bundler.
- **Panel registration: `async_register_built_in_panel` with `component_name="custom"`.** The previous `async_register_panel_custom` API was removed.
- **OAuth credential `auth_domain` argument.** Was passing `"Culiplan"` (capital C) as the fourth positional arg, which sets `auth_domain="Culiplan"` — HA's lookup uses `auth_domain="culiplan"` (matching the domain), so the credential was stored under a key HA never looked up. Argument removed (defaults to `DOMAIN`).

### HA 2024.10 – 2026.6 compatibility sweep

The CI matrix tested HA 2024.10 + 2025.4 (Python 3.12); a user installed on HA 2026.6.0 / Python 3.14.2 and hit six API breakages we hadn't caught. Each is fixed and the CI matrix now also covers HA 2026.6 / Python 3.14 so this class of issue lands as a red build:

- `register_static_path` (sync, blocking-IO) → `async_register_static_paths` + `StaticPathConfig` with an `ImportError` fallback for the 2024.10 lane.
- `DataUpdateCoordinator.__init__` now requires `config_entry=` kwarg (HA 2025.10+) — passed with a `TypeError` catch for older HA.
- `OptionsFlow.__init__(config_entry)` removed (HA 2025.12+) — switched to no-arg ctor + `self.config_entry` framework injection.
- `async_create_issue` no longer accepts `is_persistent` (HA 2025.4+) — kwarg dropped (default was False anyway).
- `hass.components.lovelace` proxy removed (HA 2025.8+) — switched to `hass.data.get("lovelace")`.
- AI SDK pins relaxed (`==` → `>=`) so pip can resolve Python 3.14 wheels (the `openai==1.77.0` wheel does not exist for 3.14).

### Added

- **Settings dialog redesigned with HA selectors.** `NumberSelector` (slider + box), `SelectSelector` (LIST + DROPDOWN modes), `BooleanSelector`, `TextSelector(PASSWORD/URL, autocomplete=off)`. Localized strings for every step (`options.step.*` and `options.error.*` blocks added to `strings.json`). Replaces unlabeled raw schema keys (`ai_mode`, `byok_provider`, `local_endpoint`) that the old options flow rendered.
- **`async_step_reconfigure`** (Gold-tier "reconfiguration-flow" rule). Fetches the user's Culiplan account ID from `/api/users/me` after OAuth, compares against the entry's `unique_id`, and aborts with `wrong_account` on mismatch — preventing accidental re-pointing of an entry at a different account. On match, merges the new tokens into existing entry data and triggers a reload. Same-account reconfigure preserves AI mode / BYOK / Mealie state.
- **`OptionsFlowWithReload` equivalent.** `__init__.py` now registers an update listener so OptionsFlow saves auto-reload the entry. Works on the supported 2024.10 / 2025.4 CI matrix where `OptionsFlowWithReload` isn't yet exported.
- **Sidebar icon `mdi:chef-hat`** (replacing `mdi:silverware-fork-knife`) for brand consistency with the integration card and brand assets.
- **Local brand assets** (`custom_components/culiplan/brand/icon.png` + `logo.png`) for HA device-card branding. PR to `home-assistant/brands` is prepared at `/tmp/brands/add-culiplan` but not yet pushed — picker placeholder remains until that lands.

### Documentation

- Design doc: `backlog/docs/ha-integration-settings-redesign-2026-06-05.md` (Settings page IA + rationale).
- Handoff doc: `backlog/docs/ha-integration-handoff-2026-06-05.md`.
- UX roadmap: `backlog/docs/ha-integration-ux-improvements-2026-06-05.md` (P0–P5, F1–F9, pre-HACS gate list).

## [0.1.1] — 2026-04-26

Beta release. Initial OAuth flow, AI provider selection, scaffolded entities. **Superseded by 0.2.0** — users upgrading should reinstall via HACS.

## [0.1.0] — 2026-04-25

### Added

- Initial scaffold: `manifest.json`, `__init__.py`, `config_flow.py`, `const.py`, `api.py`, `coordinator.py`.
- OAuth 2.0 config flow using HA's `application_credentials` + `config_entry_oauth2_flow` helpers — connects to `https://api.culiplan.com/api/oauth/authorize` and `/api/oauth/token`.
- AI provider selection step: Cloud AI (default), BYOK, Local AI.
- Platform stubs: `calendar.py`, `sensor.py`, `todo.py`.
- Translations: en, nl, de, fr, es.
- LICENSE (Apache 2.0).
- CI: hassfest + HACS action on push / pull_request.
- Pre-commit: gitleaks secret scanning.

[0.2.6]: https://github.com/culiplan/home-assistant-culiplan/releases/tag/v0.2.6
[0.2.5]: https://github.com/culiplan/home-assistant-culiplan/releases/tag/v0.2.5
[0.2.4]: https://github.com/culiplan/home-assistant-culiplan/releases/tag/v0.2.4
[0.2.3]: https://github.com/culiplan/home-assistant-culiplan/releases/tag/v0.2.3
[0.2.2]: https://github.com/culiplan/home-assistant-culiplan/releases/tag/v0.2.2
[0.2.1]: https://github.com/culiplan/home-assistant-culiplan/releases/tag/v0.2.1
[0.2.0]: https://github.com/culiplan/home-assistant-culiplan/releases/tag/v0.2.0
[0.1.1]: https://github.com/culiplan/home-assistant-culiplan/releases/tag/v0.1.1
[0.1.0]: https://github.com/culiplan/home-assistant-culiplan/releases/tag/v0.1.0
