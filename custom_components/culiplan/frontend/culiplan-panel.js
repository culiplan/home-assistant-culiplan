/**
 * culiplan-panel.js
 *
 * Custom HA sidebar panel for the Culiplan integration.
 *
 * Why a custom panel instead of the built-in iframe panel:
 *   HA's iframe panel navigates the top-level browser context to the panel
 *   URL, so the Authorization header is never sent — the view returns 401.
 *   This panel runs inside HA's authenticated frontend, fetches the SSO
 *   redirect URL via XHR (with the HA bearer token in the header), then sets
 *   the iframe src to the returned URL. The code lives in the fragment (#),
 *   so it is never sent to any server after the initial navigation.
 *
 * Why vanilla web components rather than Lit:
 *   HA serves panel module URLs straight to the browser as ES modules — there
 *   is no bundler step, so `import { LitElement } from "lit"` (bare specifier)
 *   does not resolve. Rather than vendoring lit (~50KB of third-party JS) or
 *   depending on a CDN, this file uses plain Custom Elements + Shadow DOM.
 *   The component surface (loading / ready / error states with retry) is small
 *   enough that the manual DOM code is shorter than the Lit version would have
 *   been once `lit-all.min.js` is included.
 *
 * Smoke test cases (manual, no test harness):
 *   - Happy path: panel renders iframe pointing at culiplan.com/ha-bridge#<code>
 *   - No config entry: error card with "no_entry" message
 *   - Backend down: error card with "exchange_failed" message
 *   - Retry button triggers re-fetch (backend codes are single-use)
 *   - HA design tokens applied in error card (looks native)
 *
 * @license Apache-2.0
 */

/**
 * How long (in ms) we consider the fetched code still valid before
 * forcing a re-fetch. The backend issues 60-second codes; we use 50s
 * to give a comfortable margin for the iframe load.
 */
const CODE_VALID_MS = 50_000;

/**
 * `not_ready` (the integration is starting or reloading): how many more times
 * the panel quietly re-asks, and how long it waits between tries. The launch
 * view has already waited 15 s on its side, so this covers a slow HA startup.
 */
const NOT_READY_MAX_RETRIES = 4;
const NOT_READY_RETRY_MS = 3000;

/**
 * Origin of the embedded Culiplan web app. The launch endpoint returns a
 * `redirect_url` on this origin (https://culiplan.com/ha-bridge#...), so
 * postMessage must target it explicitly — `"*"` would leak the message to
 * whatever happens to be in the iframe if the URL ever changed.
 */
const CULIPLAN_ORIGIN = "https://culiplan.com";

/**
 * HA design tokens we forward to the embedded app. The web app keeps a
 * matching whitelist so an arbitrary postMessage cannot inject arbitrary
 * CSS variables. Keep this list in sync with `ALLOWED_HA_TOKENS` in
 * `packages/front/src/App.tsx`. Values are resolved to rgb()/rgba() before
 * posting (see _resolveThemeTokens).
 */
const HA_THEME_TOKEN_NAMES = [
  "--primary-color",
  "--primary-background-color",
  "--secondary-background-color",
  "--card-background-color",
  "--primary-text-color",
  "--secondary-text-color",
  "--divider-color",
  "--text-primary-color",
  "--accent-color",
  "--error-color",
  "--success-color",
  "--warning-color",
];

/**
 * Colour the theme probe inherits when a token is not a valid colour. Written
 * exactly as getComputedStyle reports it so the comparison is a string match.
 */
const THEME_PROBE_SENTINEL = "rgb(1, 2, 3)";

const STYLES = `
  /*
   * Height must be VIEWPORT-relative, not ancestor-relative.
   *
   * HA mounts a custom panel (component_name "custom", embed_iframe false)
   * without giving <ha-panel-custom> a definite height, so a \`height: 100%\`
   * here resolves to \`auto\`: the host shrinks to content height (~150px) and
   * the iframe collapses with it. 100vh does not depend on any ancestor.
   *
   * The custom panel renders full-bleed — HA draws no toolbar above it — so
   * the full viewport height is correct with no header offset to subtract.
   * 100dvh (progressive enhancement; ignored by browsers that lack it)
   * tracks the dynamic viewport so mobile browser chrome does not clip the
   * bottom of the app.
   */
  :host {
    display: flex;
    flex-direction: column;
    height: 100vh;
    height: 100dvh;
    width: 100%;
  }
  /*
   * The render path wraps all content in <div class="culiplan-body">, so the
   * flex chain has to run :host -> .culiplan-body -> .fill without a gap. A
   * plain block wrapper here silently breaks it: .fill's \`flex: 1\` would be
   * inert (no flex container above it) and an iframe with no resolved height
   * falls back to the HTML default of 150px — the exact symptom this whole
   * fix is about.
   */
  .culiplan-body {
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
    width: 100%;
  }
  /* flex child: min-height 0 stops the default \`auto\` minimum from letting
     iframe content push the box past the host. */
  .fill {
    flex: 1 1 auto;
    width: 100%;
    min-height: 0;
    border: none;
    display: block;
  }
  .error-container,
  .loading-container {
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 24px;
    box-sizing: border-box;
  }
  .loading-container {
    color: var(--secondary-text-color, #727272);
    font-size: 1rem;
    gap: 12px;
  }
  .error-card {
    background: var(--card-background-color, #fff);
    color: var(--primary-text-color, #212121);
    border-radius: 12px;
    padding: 32px 40px;
    max-width: 480px;
    width: 100%;
    box-shadow: var(--ha-card-box-shadow, 0 2px 8px rgba(0, 0, 0, 0.12));
    text-align: center;
  }
  .error-icon {
    font-size: 48px;
    margin-bottom: 16px;
  }
  .error-title {
    font-size: 1.25rem;
    font-weight: 600;
    margin: 0 0 8px;
    color: var(--primary-text-color, #212121);
  }
  .error-message {
    font-size: 0.95rem;
    color: var(--secondary-text-color, #727272);
    margin: 0 0 24px;
    line-height: 1.5;
  }
  .retry-button {
    background: var(--primary-color, #03a9f4);
    color: var(--text-primary-color, #fff);
    border: none;
    border-radius: 8px;
    padding: 10px 28px;
    font-size: 0.95rem;
    font-weight: 500;
    cursor: pointer;
    transition: opacity 0.15s;
  }
  .retry-button:hover { opacity: 0.85; }
  .retry-button:active { opacity: 0.7; }
  .button-row {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    justify-content: center;
  }
  .retry-button.secondary {
    background: transparent;
    color: var(--primary-color, #03a9f4);
    border: 1px solid var(--divider-color, #e0e0e0);
  }
  .spinner {
    width: 24px;
    height: 24px;
    border: 3px solid var(--divider-color, #e0e0e0);
    border-top-color: var(--primary-color, #03a9f4);
    border-radius: 50%;
    animation: culiplan-spin 0.8s linear infinite;
  }
  @keyframes culiplan-spin { to { transform: rotate(360deg); } }
`;

class CuliplanPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });

    // Internal state — re-render is triggered via _render() after each mutation.
    this._state = "loading"; // "loading" | "ready" | "error"
    this._redirectUrl = "";
    this._errorMessage = "";
    /**
     * Machine-readable failure code from the launch endpoint (no_entry,
     * token_expired, exchange_failed, network_error, invalid_response) or a
     * panel-local code (ha_session, reload_failed). Drives which recovery
     * actions the error card offers. Null while not in an error state.
     * @type {string | null}
     */
    this._errorCode = null;
    /** @type {number | null} HTTP status that accompanied the failure, if any. */
    this._errorStatus = null;
    /**
     * True when the iframe is showing the unauthenticated app (login fallback)
     * rather than an SSO-bridged session. See _loginFallback().
     */
    this._isFallback = false;
    /** @type {number | null} Timestamp when the current code was fetched */
    this._fetchedAt = null;
    /**
     * One-time verifier that pairs with the current launch code (integration
     * >= 0.16.2). Handed to the Culiplan iframe over postMessage, never put in
     * a URL; the bridge page redeems code + verifier. Null for the login
     * fallback or if the launch endpoint didn't return one.
     * @type {string | null}
     */
    this._verifier = null;
    /** Silent retries spent on `not_ready` (integration still starting). */
    this._notReadyRetries = 0;

    /** @type {object | null} HA frontend injects this after the element is attached. */
    this._hass = null;
    this._hasLaunched = false;

    /**
     * Reference to the currently-mounted iframe (once `state === "ready"`),
     * and a flag set after its `load` event has fired. The hass setter uses
     * these to forward theme-token updates without re-posting before the
     * iframe is ready to receive them.
     * @type {HTMLIFrameElement | null}
     */
    this._iframe = null;
    this._iframeLoaded = false;
    /** Last theme payload posted (JSON), so unchanged hass updates are skipped. */
    this._lastThemePayload = null;
    /** @type {CanvasRenderingContext2D | null} Lazily created colour normaliser. */
    this._colorCtx = null;

    // Bound once so addEventListener/removeEventListener pair up correctly.
    this._onMessage = this._onMessage.bind(this);
  }

  /**
   * HA's frontend sets the `hass` property on the panel element on every
   * state update. We trigger the first launch as soon as it appears so we
   * can read the access token. We also re-post the theme tokens on every
   * update so a user switching HA themes mid-session sees the embedded app
   * follow along.
   */
  set hass(value) {
    this._hass = value;
    if (!this._hasLaunched) {
      this._hasLaunched = true;
      this._launch();
    }
    if (this._iframe && this._iframeLoaded) {
      this._postThemeTokens(this._iframe);
      this._postIntegrationStatus(this._iframe);
    }
  }
  get hass() {
    return this._hass;
  }

  /**
   * Resolve HA's design tokens to final colours and post them to the
   * embedded Culiplan app. Called on iframe load (`force`) and on every
   * `hass` state update; identical payloads are skipped.
   *
   * `getPropertyValue` returns the raw declared text, and custom themes
   * (Catppuccin, iOS, Google, Noctis, Material You...) declare tokens as
   * `var(--other)`, `hsl()`, named colours or `color-mix()`, which the
   * cross-origin iframe cannot resolve. Each token is therefore resolved here
   * in HA's document with a hidden probe element (`color: var(--token)`), so
   * the app always receives `rgb()`/`rgba()`. Tokens that are not a colour
   * (a gradient or image background) are omitted.
   *
   * Wrapped in try/catch because postMessage can throw if the iframe has
   * been torn down between scheduling and firing.
   */
  _postThemeTokens(iframe, force = false) {
    try {
      if (!iframe || !iframe.contentWindow) return;
      const tokens = this._resolveThemeTokens();
      const themes = (this._hass && this._hass.themes) || {};
      const payload = {
        type: "culiplan.theme",
        tokens,
        darkMode: !!themes.darkMode,
        themeName: typeof themes.theme === "string" ? themes.theme : null,
      };
      const key = JSON.stringify(payload);
      if (!force && key === this._lastThemePayload) return;
      this._lastThemePayload = key;
      iframe.contentWindow.postMessage(payload, CULIPLAN_ORIGIN);
    } catch (_) {
      // Defensive: never let theme bridging affect the rest of the panel.
    }
  }

  /**
   * Resolve every HA_THEME_TOKEN_NAMES entry to a computed colour.
   * @returns {Record<string, string>}
   */
  _resolveThemeTokens() {
    /** @type {Record<string, string>} */
    const tokens = {};
    const styles = getComputedStyle(document.documentElement);
    const host = this.shadowRoot || document.body;
    // The outer element carries a sentinel colour. A token that is not a
    // valid colour makes `color: var(--token)` invalid at computed-value
    // time, so the probe inherits the sentinel and we know to skip it.
    const outer = document.createElement("div");
    outer.setAttribute("aria-hidden", "true");
    outer.style.cssText =
      "position:absolute;width:0;height:0;overflow:hidden;visibility:hidden;" +
      "pointer-events:none;color:" + THEME_PROBE_SENTINEL;
    const probe = document.createElement("div");
    outer.appendChild(probe);
    host.appendChild(outer);
    try {
      for (const name of HA_THEME_TOKEN_NAMES) {
        const raw = styles.getPropertyValue(name).trim();
        if (!raw) continue;
        probe.style.setProperty("color", `var(${name})`);
        const computed = getComputedStyle(probe).color.trim();
        if (!computed || computed === THEME_PROBE_SENTINEL) continue;
        tokens[name] = this._normalizeColor(computed);
      }
    } finally {
      outer.remove();
    }
    return tokens;
  }

  /**
   * Browsers report legacy colours as rgb()/rgba(), but newer syntax
   * (color-mix, oklch, color()) can stay in that space. Paint it onto a 1x1
   * canvas to get sRGB bytes; fall back to the computed string.
   * @param {string} computed
   * @returns {string}
   */
  _normalizeColor(computed) {
    if (/^rgba?\(/i.test(computed)) return computed;
    try {
      if (!this._colorCtx) {
        const canvas = document.createElement("canvas");
        canvas.width = 1;
        canvas.height = 1;
        this._colorCtx = canvas.getContext("2d", { willReadFrequently: true });
      }
      const ctx = this._colorCtx;
      if (!ctx) return computed;
      ctx.clearRect(0, 0, 1, 1);
      ctx.fillStyle = "#000";
      ctx.fillStyle = computed;
      ctx.fillRect(0, 0, 1, 1);
      const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
      if (a === 255) return `rgb(${r}, ${g}, ${b})`;
      return `rgba(${r}, ${g}, ${b}, ${Math.round((a / 255) * 1000) / 1000})`;
    } catch (_) {
      return computed;
    }
  }

  /**
   * Find the HACS-managed `update.*` entity for this integration, if present.
   * HACS exposes one update entity per managed repo; we match by entity_id or
   * its `title`/friendly name containing "culiplan". Returns the HA state
   * object or null (e.g. integration installed manually, or HACS update
   * entities disabled).
   */
  _findUpdateEntity() {
    const states = this._hass && this._hass.states;
    if (!states) return null;
    for (const entityId in states) {
      if (!entityId.startsWith("update.")) continue;
      const st = states[entityId];
      const attrs = (st && st.attributes) || {};
      const title = String(attrs.title || attrs.friendly_name || "").toLowerCase();
      if (entityId.toLowerCase().includes("culiplan") || title.includes("culiplan")) {
        return st;
      }
    }
    return null;
  }

  /**
   * Post the integration's update status into the embedded app so it can show
   * the in-panel nudge / Settings section. Sourced from the HACS update entity
   * (installed/latest versions, whether an update is available). The web app
   * sends `culiplan.haUpdateCommand` messages back (see `_onMessage`).
   */
  _postIntegrationStatus(iframe) {
    try {
      if (!iframe || !iframe.contentWindow) return;
      const st = this._findUpdateEntity();
      let payload;
      if (st) {
        const attrs = st.attributes || {};
        payload = {
          type: "culiplan.haUpdate",
          hasEntity: true,
          entityId: st.entity_id,
          installed: attrs.installed_version || null,
          latest: attrs.latest_version || null,
          updateAvailable: st.state === "on",
          inProgress: !!attrs.in_progress,
          releaseUrl: attrs.release_url || null,
        };
      } else {
        payload = { type: "culiplan.haUpdate", hasEntity: false };
      }
      iframe.contentWindow.postMessage(payload, CULIPLAN_ORIGIN);
    } catch (_) {
      // Defensive: never let status bridging affect the rest of the panel.
    }
  }

  /**
   * Handle commands the embedded app sends back: refresh (force HACS to
   * re-check GitHub), install (download the new version via HACS), restart
   * (apply it). Strictly validated: must come from our iframe at the Culiplan
   * origin, and only the three known actions are honoured.
   */
  _onMessage(event) {
    try {
      if (event.origin !== CULIPLAN_ORIGIN) return;
      const iframe = this._iframe;
      if (!iframe || event.source !== iframe.contentWindow) return;
      const data = event.data;
      if (!data) return;

      // Session re-launch: the embedded app's short-lived access token expired
      // (the iframe holds no refresh token by design). Fetch a fresh one-time
      // launch code and reload the iframe with a new session — instead of the
      // app falling back to the web login, which can't work in an iframe
      // (Google blocks its OAuth pages from being framed).
      // The bridge page is ready to redeem and asks for the verifier.
      if (data.type === "culiplan.haBridgeReady") {
        this._postVerifier(iframe);
        return;
      }

      if (data.type === "culiplan.haRelaunch") {
        this._fetchedAt = null; // force _isCodeFresh() to return false
        // If we're already in the direct-login fallback, the SSO bridge was
        // failing — re-running it would just fail again. Reload the login
        // surface instead of bouncing through a doomed bridge attempt.
        if (this._isFallback) {
          this._loginFallback();
        } else {
          this._launch();
        }
        return;
      }

      if (data.type !== "culiplan.haUpdateCommand") return;
      if (!this._hass || typeof this._hass.callService !== "function") return;

      // Our own entity, whatever the message says.
      const entityId = this._findUpdateEntity()?.entity_id;
      const post = (extra) => {
        if (iframe.contentWindow) {
          iframe.contentWindow.postMessage(
            { type: "culiplan.haUpdate", ...extra },
            CULIPLAN_ORIGIN,
          );
        }
      };

      switch (data.action) {
        case "refresh":
          if (entityId) {
            this._hass
              .callService("homeassistant", "update_entity", { entity_id: entityId })
              .catch(() => {});
          }
          // Re-post once the refreshed state has had time to propagate.
          setTimeout(() => this._postIntegrationStatus(this._iframe), 4000);
          break;
        case "install":
          if (!entityId) return;
          this._hass
            .callService("update", "install", { entity_id: entityId })
            .then(() => {
              post({ installComplete: true });
              this._postIntegrationStatus(this._iframe);
            })
            .catch((e) => post({ installError: String((e && e.message) || e) }));
          break;
        case "restart":
          this._hass.callService("homeassistant", "restart").catch(() => {});
          break;
      }
    } catch (_) {
      // Never let a stray message break the panel.
    }
  }

  connectedCallback() {
    window.addEventListener("message", this._onMessage);
    this._render();
  }

  disconnectedCallback() {
    window.removeEventListener("message", this._onMessage);
  }

  /**
   * Returns true if we have a redirect URL that has not yet expired.
   * Browser back/forward: if the panel is re-mounted within CODE_VALID_MS of
   * the last fetch, we reuse the existing URL instead of spending another
   * single-use code.
   */
  _isCodeFresh() {
    return (
      this._state === "ready" &&
      this._redirectUrl &&
      this._fetchedAt !== null &&
      Date.now() - this._fetchedAt < CODE_VALID_MS
    );
  }

  async _launch() {
    if (this._isCodeFresh()) return;

    this._state = "loading";
    this._redirectUrl = "";
    this._verifier = null;
    this._errorMessage = "";
    this._render();

    // Use hass.callApi() rather than a raw fetch + manual token extraction.
    // It pulls a valid token off the hass object internally and handles
    // refresh across HA versions, so we never have to read the private
    // _hass.auth.data.access_token field (which broke when HA rotated the
    // session today). Path is "culiplan/launch" — callApi auto-prefixes /api/.
    // On non-2xx, callApi throws { status_code, body }.
    if (!this._hass || typeof this._hass.callApi !== "function") {
      this._fail(
        "Home Assistant is not ready yet. Try refreshing the page.",
      );
      return;
    }

    let data;
    try {
      // ?binding=verifier: this panel hands the verifier to the iframe, so the
      // launch view may bind the code to it. Without it (an older panel script
      // still running in an open tab after an update) the code stays
      // network-bound, which that older panel can complete.
      data = await this._hass.callApi("GET", "culiplan/launch?binding=verifier");
    } catch (err) {
      this._fetchedAt = null;
      const status = err && err.status_code;
      // launch_view.py returns a machine-readable `error` code alongside the
      // human `message`. Earlier versions threw the code away; we keep it so
      // the error card can offer the right recovery action per cause.
      const code = (err && err.body && err.body.error) || null;
      const message =
        (err && err.body && err.body.message) ||
        `Unexpected error from launch endpoint${status ? ` (HTTP ${status})` : ""}.`;

      this._logFailure(code, status, message);

      // The integration is starting or reloading (HA startup, options change,
      // update). The launch view already waited 15 s; keep the spinner and try
      // a few more times before showing anything.
      if (code === "not_ready" && this._notReadyRetries < NOT_READY_MAX_RETRIES) {
        this._notReadyRetries += 1;
        this._fetchedAt = null;
        setTimeout(() => this._launch(), NOT_READY_RETRY_MS);
        return;
      }

      // HA's own session expired (the panel couldn't even authenticate to its
      // own backend) — re-fetching won't help until the page reloads.
      if (status === 401) {
        this._fail(
          "Home Assistant session expired. Refresh the page and try again.",
          "ha_session",
          status,
        );
        return;
      }

      // The backend got a valid HA token but rejected it (revoked grant, token
      // desync). Re-running the bridge will fail the same way, but the user CAN
      // still sign in directly: load the app unauthenticated and let its
      // in-iframe login form take over. `exchange_failed` is the pre-v0.14.0
      // code for the same condition — kept so a cached older panel still
      // recovers gracefully. `backend_unavailable` deliberately does NOT fall
      // here: that's a transient backend outage where retrying is correct.
      if (code === "auth_rejected" || code === "exchange_failed") {
        this._loginFallback();
        return;
      }

      this._fail(message, code, status);
      return;
    }

    const redirectUrl = data?.redirect_url;
    if (!redirectUrl || typeof redirectUrl !== "string") {
      this._fail(
        "Culiplan returned an unexpected response. Please try again.",
      );
      return;
    }

    this._redirectUrl = redirectUrl;
    this._notReadyRetries = 0;
    this._verifier = typeof data.verifier === "string" ? data.verifier : null;
    this._fetchedAt = Date.now();
    this._state = "ready";
    this._render();
  }

  _fail(message, code = null, status = null) {
    this._state = "error";
    this._errorMessage = message;
    this._errorCode = code;
    this._errorStatus = status;
    this._isFallback = false;
    this._render();
  }

  /**
   * Emit a structured breadcrumb for an SSO-bridge failure. Stays in the
   * browser console (the panel has no authenticated channel back to Culiplan
   * once the bridge has failed), but gives us — and any user who shares their
   * logs — a consistent, greppable trace: which error code, which HTTP status,
   * which integration/HA build. The server-side counterpart is the
   * `sso_exchange_auth_failed` audit event in the backend exchange route.
   */
  _logFailure(code, status, message) {
    try {
      const haVersion =
        (this._hass && this._hass.config && this._hass.config.version) || null;
      // Read the live installed version off the HACS update entity rather than
      // hard-coding it (which would silently drift from manifest.json). Null
      // when the integration was installed manually / has no update entity.
      const updateEntity = this._findUpdateEntity();
      const integrationVersion =
        (updateEntity &&
          updateEntity.attributes &&
          updateEntity.attributes.installed_version) ||
        null;
      // eslint-disable-next-line no-console
      console.warn("[culiplan][panel] SSO bridge launch failed", {
        code: code || "unknown",
        status: status || null,
        message,
        integrationVersion,
        haVersion,
      });
    } catch (_) {
      // Logging must never throw.
    }
  }

  /**
   * Hand the launch verifier to the bridge page. Sent on iframe load and
   * whenever the page asks (culiplan.haBridgeReady), whichever comes first;
   * repeats are harmless. Only ever posted to the Culiplan origin, so no
   * other page can receive it.
   */
  _postVerifier(iframe) {
    try {
      if (!this._verifier || !iframe || !iframe.contentWindow) return;
      iframe.contentWindow.postMessage(
        { type: "culiplan.haVerifier", verifier: this._verifier },
        CULIPLAN_ORIGIN,
      );
    } catch (_) {
      // iframe torn down between scheduling and firing — nothing to hand over.
    }
  }

  _onIframeError = () => {
    this._fetchedAt = null;
    this._logFailure("iframe_load", null, "iframe failed to load");
    this._fail(
      "The Culiplan page could not load inside Home Assistant. " +
        "This may be a content security policy issue or a temporary outage.",
      "iframe_load",
    );
  };

  _retry = () => {
    this._fetchedAt = null;
    this._notReadyRetries = 0;
    this._launch();
  };

  /**
   * Load the Culiplan web app *unauthenticated* (no SSO code) so its own
   * in-iframe login form can take over. Used when the SSO exchange is rejected
   * by the backend (exchange_failed): re-running the bridge would fail
   * identically, but the user can still sign in directly. The front-end detects
   * `embed=ha` + unauthenticated state and surfaces email/password + magic-link
   * (social SSO is hidden — Google blocks its pages inside iframes).
   */
  _loginFallback() {
    this._redirectUrl = `${CULIPLAN_ORIGIN}/?embed=ha`;
    this._verifier = null;
    this._fetchedAt = null; // not a single-use code — never treat as "fresh"
    this._isFallback = true;
    this._errorCode = null;
    this._errorMessage = "";
    this._state = "ready";
    this._render();
  }

  /**
   * Navigate HA's frontend without a full reload. The panel lives in HA's
   * top-level document, so we use the standard custom-element pattern:
   * pushState + a `location-changed` event that HA's router listens for.
   * Falls back to a hard navigation if anything throws.
   */
  _navigate(path) {
    try {
      history.pushState(null, "", path);
      window.dispatchEvent(
        new CustomEvent("location-changed", { detail: { replace: false } }),
      );
    } catch (_) {
      window.location.assign(path);
    }
  }

  /** Deep-link to the Culiplan integration page so the user can re-link / re-auth. */
  _reconnect = () => {
    this._navigate("/config/integrations/integration/culiplan");
  };

  /**
   * Reload the Culiplan config entry (softer than restarting all of HA), then
   * re-launch. Looks the entry up via the WS API since the panel isn't handed
   * one directly; if that fails, fall back to the integration page.
   */
  _reloadIntegration = async () => {
    if (!this._hass || typeof this._hass.callWS !== "function") {
      this._reconnect();
      return;
    }
    this._state = "loading";
    this._render();
    try {
      const entries = await this._hass.callWS({
        type: "config_entries/get",
        domain: "culiplan",
      });
      const list = Array.isArray(entries) ? entries : [];
      if (!list.length) {
        this._reconnect();
        return;
      }
      // All accounts: the list does not say which one belongs to this person.
      for (const entry of list) {
        if (entry.disabled_by) continue;
        await this._hass.callApi(
          "POST",
          `config/config_entries/entry/${entry.entry_id}/reload`,
        );
      }
      this._retry();
    } catch (e) {
      this._logFailure("reload_failed", null, String((e && e.message) || e));
      this._fail(
        "Could not reload the Culiplan integration. Open the integration page to re-link it.",
        "reload_failed",
      );
    }
  };

  /** Install the available integration update via the HACS update entity. */
  _installUpdate = () => {
    const st = this._findUpdateEntity();
    if (!st || typeof this._hass.callService !== "function") return;
    this._state = "loading";
    this._render();
    this._hass
      .callService("update", "install", { entity_id: st.entity_id })
      .then(() => this._retry())
      .catch((e) => {
        this._logFailure("update_install_failed", null, String((e && e.message) || e));
        this._fail(
          "Could not install the update. Try again from Settings → Updates.",
          "update_install_failed",
        );
      });
  };

  /**
   * Map the current error code to the recovery buttons the card should show.
   * Returns an array of { label, primary, onClick }.
   */
  _errorActions() {
    const tryAgain = { label: "Try again", primary: true, onClick: this._retry };
    // Only an administrator can open the integration page or reload it.
    if (this._hass?.user?.is_admin === false) return [tryAgain];
    switch (this._errorCode) {
      case "no_entry":
        // Not linked yet → only re-linking helps.
        return [{ label: "Connect Culiplan", primary: true, onClick: this._reconnect }];
      case "choose_account":
        // Two or more accounts, none set to this user → choose in the settings.
        return [
          { label: "Open Culiplan settings", primary: true, onClick: this._reconnect },
          { label: "Try again", primary: false, onClick: this._retry },
        ];
      case "entry_error":
        // The entry failed to start (often: needs reauthentication).
        return [
          { label: "Open Culiplan settings", primary: true, onClick: this._reconnect },
          { label: "Reload integration", primary: false, onClick: this._reloadIntegration },
        ];
      case "token_expired":
        // Grant went stale → re-link, or try a softer integration reload first.
        return [
          { label: "Reconnect Culiplan", primary: true, onClick: this._reconnect },
          { label: "Reload integration", primary: false, onClick: this._reloadIntegration },
        ];
      default:
        // network_error, invalid_response, ha_session, iframe_load, transient.
        return [tryAgain];
    }
  }

  _render() {
    const shadow = this.shadowRoot;
    if (!shadow) return;

    // Idempotent first render: inject the stylesheet once, then swap the body.
    if (!shadow.querySelector("style")) {
      const style = document.createElement("style");
      style.textContent = STYLES;
      shadow.appendChild(style);
    }
    let body = shadow.querySelector(".culiplan-body");
    if (!body) {
      body = document.createElement("div");
      body.className = "culiplan-body";
      // Height comes from the .culiplan-body rule in STYLES, not an inline
      // style — see the comment there about keeping the flex chain unbroken.
      shadow.appendChild(body);
    }
    body.replaceChildren(this._buildContent());
  }

  _buildContent() {
    // Any non-"ready" state means the iframe is being torn down. Drop the
    // stale ref so the hass setter doesn't try to postMessage into it.
    if (this._state !== "ready") {
      this._iframe = null;
      this._iframeLoaded = false;
    }

    if (this._state === "loading") {
      const wrap = document.createElement("div");
      wrap.className = "loading-container";
      const spinner = document.createElement("div");
      spinner.className = "spinner";
      const label = document.createElement("span");
      label.textContent = "Connecting to Culiplan…";
      wrap.append(spinner, label);
      return wrap;
    }

    if (this._state === "error") {
      const wrap = document.createElement("div");
      wrap.className = "error-container";
      const card = document.createElement("div");
      card.className = "error-card";

      const icon = document.createElement("div");
      icon.className = "error-icon";
      icon.textContent = "⚠️";

      const title = document.createElement("p");
      title.className = "error-title";
      title.textContent = "Could not open Culiplan";

      const msg = document.createElement("p");
      msg.className = "error-message";
      msg.textContent = this._errorMessage;

      // Recovery buttons chosen by error code (reconnect / reload / retry).
      const actions = this._errorActions();

      // If a HACS update is available, a stale integration is a plausible cause
      // of the failure — offer to install it as a secondary action.
      const updateState = this._findUpdateEntity();
      if (updateState && updateState.state === "on") {
        const latest =
          (updateState.attributes && updateState.attributes.latest_version) || "";
        actions.push({
          label: latest ? `Update to ${latest}` : "Install update",
          primary: false,
          onClick: this._installUpdate,
        });
      }

      const buttonRow = document.createElement("div");
      buttonRow.className = "button-row";
      for (const action of actions) {
        const button = document.createElement("button");
        button.className = action.primary
          ? "retry-button"
          : "retry-button secondary";
        button.textContent = action.label;
        button.addEventListener("click", action.onClick);
        buttonRow.append(button);
      }

      card.append(icon, title, msg, buttonRow);
      wrap.append(card);
      return wrap;
    }

    // state === "ready"
    const iframe = document.createElement("iframe");
    iframe.className = "fill";
    iframe.title = "Culiplan";
    iframe.setAttribute(
      "sandbox",
      "allow-scripts allow-same-origin allow-forms allow-popups",
    );
    // Delegate camera permission into the cross-origin iframe so the embedded
    // Culiplan app can call getUserMedia for barcode scanning (kitchen-tablet
    // use case — scan a product to add it to the pantry). HA's *built-in*
    // iframe panel hardcodes allow="fullscreen" and can't do this, but this
    // custom panel owns its iframe, so we grant camera here. On a wall-mounted
    // tablet the app defaults to the front camera (the rear faces the wall).
    iframe.setAttribute("allow", "camera; fullscreen");
    iframe.addEventListener("error", this._onIframeError);
    // Attach the load handler BEFORE setting `src` so we don't miss the
    // load event for fast-cached responses. The handler forwards HA's
    // current theme tokens into the iframe; the hass setter re-posts on
    // every subsequent state update.
    this._iframeLoaded = false;
    iframe.addEventListener("load", () => {
      this._iframeLoaded = true;
      this._postVerifier(iframe);
      this._postThemeTokens(iframe, true);
      this._postIntegrationStatus(iframe);
    });
    iframe.src = this._redirectUrl;
    this._iframe = iframe;
    return iframe;
  }
}

// HA re-imports the panel module when the integration re-registers the panel
// (for example after an update). A custom element can't be redefined, so the
// first definition stays for the life of the page; skip instead of throwing.
if (!customElements.get("culiplan-panel")) {
  customElements.define("culiplan-panel", CuliplanPanel);
}
