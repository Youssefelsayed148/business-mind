/**
 * Widget loader (docs/09) — the ONLY deliverable the customer's site embeds:
 *
 *   <script src="https://<this-deployment>/widget/v1/loader.js" data-locator="w…"></script>
 *
 * The locator is NOT a secret (docs/05): it merely names the bot; all
 * authority stays server-side (short-lived capability tokens, rate limits).
 *
 * Everything else lives in the sandboxed iframe at /widget/frame on the SAME
 * origin as this deployment — the iframe talks to the public API same-origin
 * (no CORS, no third-party cookies), and the customer page can never script
 * the frame beyond the postMessage channel below.
 *
 * Protocol (postMessage):
 *   parent → iframe  {type:"chatbot:locator", locator}
 *   iframe → parent  {type:"chatbot:ready"} — the parent answers with the locator
 *                    {type:"chatbot:size", height} — informational only, kept for older
 *                    loaders: the panel height is owned by the loader's CSS below
 *                    (bounded, never fed back from the frame, which can only report
 *                    its own current height)
 *                    {type:"chatbot:brand", colour, position, dir}
 *                    {type:"chatbot:close"} — viewport Escape inside the frame
 * Public API contract: docs/05 (config/session/messages), docs/14 §7/§11.
 */
(function () {
  "use strict";

  var VERSION = "v1";
  /* GENERATED_WIDGET_TOKENS */
  var widgetTokens = "/* Canonical semantic tokens, shared by dashboard and scoped widget surfaces.\n *\n * Dashboard look: the Osiris design system shared with ManyOsirisChat\n *   graphite neutrals, Osiris blue #1F5EFF, flat surfaces (hairline borders, no shadows),\n *   tight radii, Inter Tight for Latin text with Cairo kept for Arabic.\n * The embedded website widget (.widget-frame) is pinned to its previous values at the end of\n * this file, so client websites see no change from the dashboard redesign.\n * Chart colours are unchanged: their contrast was verified for both themes (ADR, charts). */\n.chatbot-widget-button,.chatbot-widget-frame {\n  color-scheme: dark;\n  --bg: #0e0e0e;\n  --surface: #161616;\n  --surface-raised: #1b1b1b;\n  --surface-hover: #222222;\n  --text: #ededed;\n  --muted: #9a9a9a;\n  --border: #262626;\n  --border-strong: #343434;\n  --accent: #6a90ff;\n  --accent-soft: #16213d;\n  --button: #1f5eff;\n  --button-hover: #1446d9;\n  --button-text: #ffffff;\n  --danger: #f87171;\n  --danger-soft: #2a1414;\n  --success: #6ee7b7;\n  --success-soft: #0f2a20;\n  --warning: #fcd34d;\n  --warning-soft: #2a2110;\n  --focus: #6a90ff;\n  --overlay: #000000a6;\n  --shadow: 0 0 0 1px #ffffff0f, 0 16px 40px -16px #00000080;\n  --radius: 10px;\n  --radius-sm: 6px;\n  --space-1: 0.25rem;\n  --space-2: 0.5rem;\n  --space-3: 0.75rem;\n  --space-4: 1rem;\n  --space-5: 1.5rem;\n  --space-6: 2rem;\n  --space-7: 3rem;\n  --font: ui-sans-serif, system-ui, -apple-system, \"Segoe UI\", sans-serif;\n  /* Type scale (rem; 1rem = 16px). Dashboard base text is 14px like ManyOsirisChat. */\n  --text-xs: 0.75rem;\n  --text-sm: 0.8125rem;\n  --text-base: 0.875rem;\n  --text-md: 1rem;\n  --text-lg: 1.125rem;\n  --text-xl: 1.375rem;\n  --heading: clamp(1.5rem, 2.4vw, 1.75rem);\n  --leading-tight: 1.25;\n  --leading-body: 1.55;\n  /* Content width: readable line length and page container. */\n  --content-max: 90rem;\n  --measure: 65ch;\n  --form-max: 42rem;\n  --control-height: 2.25rem;\n  --ease: 120ms ease;\n  --widget-brand: #1f7a5c;\n  --ink-light: #ffffff;\n  --ink-dark: #000000;\n  /* Chart colours. Categorical: each >= 3:1 on --surface and --bg (WCAG 1.4.11),\n   * never the only carrier of meaning. Sequential: low to high; the two lightest\n   * (dark) / darkest-to-light steps are fills that need a border. */\n  --chart-1: #8aafff;\n  --chart-2: #5fd4b0;\n  --chart-3: #f2ce8e;\n  --chart-4: #f29bc0;\n  --chart-5: #b9a2ff;\n  --chart-6: #ffa877;\n  --chart-seq-1: #20324f;\n  --chart-seq-2: #2f4d80;\n  --chart-seq-3: #4a74c0;\n  --chart-seq-4: #6f97ee;\n  --chart-seq-5: #a9c4ff;\n  --chart-grid: #262626;\n  --chart-axis: #9a9a9a;\n}\n.chatbot-widget-button[data-theme=light],.chatbot-widget-frame[data-theme=light] {\n  color-scheme: light;\n  --bg: #f7f7f7;\n  --surface: #ffffff;\n  --surface-raised: #fafafa;\n  --surface-hover: #f4f4f4;\n  --text: #141414;\n  --muted: #6b6b6b;\n  --border: #eaeaea;\n  --border-strong: #d9d9d9;\n  --accent: #1f5eff;\n  --accent-soft: #eef3ff;\n  --button: #1f5eff;\n  --button-hover: #1446d9;\n  --button-text: #ffffff;\n  --danger: #b91c1c;\n  --danger-soft: #fef2f2;\n  --success: #047857;\n  --success-soft: #ecfdf5;\n  --warning: #92400e;\n  --warning-soft: #fffbeb;\n  --focus: #1f5eff;\n  --overlay: #00000059;\n  --shadow: 0 0 0 1px #0000000f, 0 16px 40px -16px #00000038;\n  --chart-1: #2459b4;\n  --chart-2: #0f7a5c;\n  --chart-3: #935a00;\n  --chart-4: #b0306a;\n  --chart-5: #6a43c4;\n  --chart-6: #b4510f;\n  --chart-seq-1: #dbe6fb;\n  --chart-seq-2: #a9c2ee;\n  --chart-seq-3: #6f95d8;\n  --chart-seq-4: #3e6dbd;\n  --chart-seq-5: #234f9a;\n  --chart-grid: #eaeaea;\n  --chart-axis: #6b6b6b;\n}\n@media (prefers-color-scheme: light) {\n  .chatbot-widget-button,.chatbot-widget-frame {\n    color-scheme: light;\n    --bg: #f7f7f7;\n    --surface: #ffffff;\n    --surface-raised: #fafafa;\n    --surface-hover: #f4f4f4;\n    --text: #141414;\n    --muted: #6b6b6b;\n    --border: #eaeaea;\n    --border-strong: #d9d9d9;\n    --accent: #1f5eff;\n    --accent-soft: #eef3ff;\n    --button: #1f5eff;\n    --button-hover: #1446d9;\n    --button-text: #ffffff;\n    --danger: #b91c1c;\n    --danger-soft: #fef2f2;\n    --success: #047857;\n    --success-soft: #ecfdf5;\n    --warning: #92400e;\n    --warning-soft: #fffbeb;\n    --focus: #1f5eff;\n    --overlay: #00000059;\n    --shadow: 0 0 0 1px #0000000f, 0 16px 40px -16px #00000038;\n    --chart-1: #2459b4;\n    --chart-2: #0f7a5c;\n    --chart-3: #935a00;\n    --chart-4: #b0306a;\n    --chart-5: #6a43c4;\n    --chart-6: #b4510f;\n    --chart-seq-1: #dbe6fb;\n    --chart-seq-2: #a9c2ee;\n    --chart-seq-3: #6f95d8;\n    --chart-seq-4: #3e6dbd;\n    --chart-seq-5: #234f9a;\n    --chart-grid: #eaeaea;\n    --chart-axis: #6b6b6b;\n  }\n}\n\n/* ------------------------------------------------------------------------------------------\n * Embedded website widget: pinned to the pre-redesign values (dark default, light variants),\n * so the dashboard redesign never changes what visitors see on client websites.\n * The settings-page preview builds its own tokens (lib/widget-preview.tsx) and is unaffected.\n * ------------------------------------------------------------------------------------------ */\n.widget-frame {\n  --bg: #0b1018;\n  --surface: #111925;\n  --surface-raised: #172231;\n  --surface-hover: #1e2c3d;\n  --text: #edf3fa;\n  --muted: #a3b2c6;\n  --border: #2b3a4e;\n  --accent: #8aafff;\n  --accent-soft: #20324f;\n  --button: #b1c9ff;\n  --button-text: #101e38;\n  --danger: #ffaaa5;\n  --danger-soft: #382022;\n  --success: #86ddbd;\n  --success-soft: #14372d;\n  --warning: #f2ce8e;\n  --warning-soft: #372e1d;\n  --focus: #b9d0ff;\n  --overlay: #050912b8;\n  --shadow: 0 18px 48px #00000030;\n  --radius: 16px;\n  --radius-sm: 9px;\n  --text-base: 1rem;\n  --leading-body: 1.6;\n  --control-height: 2.75rem;\n  --ease: 160ms ease;\n}\n.chatbot-widget-button[data-theme=light],.chatbot-widget-frame[data-theme=light] .widget-frame {\n  --bg: #f3f6fb;\n  --surface: #ffffff;\n  --surface-raised: #edf2f9;\n  --surface-hover: #e5edf7;\n  --text: #19263a;\n  --muted: #52647c;\n  --border: #cbd6e5;\n  --accent: #2459b4;\n  --accent-soft: #e5edff;\n  --button: #234f9a;\n  --button-text: #ffffff;\n  --danger: #a62631;\n  --danger-soft: #fff0f0;\n  --success: #176449;\n  --success-soft: #e3f4ec;\n  --warning: #745015;\n  --warning-soft: #fff2d9;\n  --focus: #2459b4;\n  --overlay: #17263a80;\n  --shadow: 0 18px 48px #1d3c5912;\n}\n@media (prefers-color-scheme: light) {\n  .chatbot-widget-button,.chatbot-widget-frame .widget-frame {\n    --bg: #f3f6fb;\n    --surface: #ffffff;\n    --surface-raised: #edf2f9;\n    --surface-hover: #e5edf7;\n    --text: #19263a;\n    --muted: #52647c;\n    --border: #cbd6e5;\n    --accent: #2459b4;\n    --accent-soft: #e5edff;\n    --button: #234f9a;\n    --button-text: #ffffff;\n    --danger: #a62631;\n    --danger-soft: #fff0f0;\n    --success: #176449;\n    --success-soft: #e3f4ec;\n    --warning: #745015;\n    --warning-soft: #fff2d9;\n    --focus: #2459b4;\n    --overlay: #17263a80;\n    --shadow: 0 18px 48px #1d3c5912;\n  }\n}\n";
  /* END_WIDGET_TOKENS */

  var script =
    document.currentScript ||
    (function () {
      var candidates = document.getElementsByTagName("script");
      for (var i = candidates.length - 1; i >= 0; i--) {
        if (candidates[i].src && candidates[i].src.indexOf("loader") !== -1) {
          return candidates[i];
        }
      }
      return null;
    })();

  if (!script) return;

  var locator = script.getAttribute("data-locator") || "";
  if (!locator) {
    console.error("[widget] Missing data-locator on the loader script tag.");
    return;
  }

  var base = new URL(script.src);
  var frameBase = base.origin;

  var state = {
    opened: false,
    brand: { colour: "", position: "right", dir: "ltr" },
  };

  // --- bubble button ---------------------------------------------------------

  var button = document.createElement("button");
  button.type = "button";
  button.className = "chatbot-widget-button";
  button.setAttribute("aria-label", "Open chat");
  button.setAttribute("aria-expanded", "false");
  button.setAttribute("data-testid", "widget-bubble");
  button.textContent = "💬";
  document.body.appendChild(button);

  button.addEventListener("click", function () {
    if (state.opened) {
      close();
    } else {
      open();
    }
  });

  function styleButton() {
    var colour = state.brand.colour || "var(--widget-brand)";
    var right = state.brand.position !== "left";
    button.style.background = colour;
    button.style.position = "fixed";
    button.style.bottom = "1.25rem";
    button.style[right ? "right" : "left"] = "1.25rem";
    button.style[right ? "left" : "right"] = "auto";
    button.style.width = "3.5rem";
    button.style.height = "3.5rem";
    button.style.borderRadius = "50%";
    button.style.border = "0";
    button.style.boxShadow = "var(--shadow)";
    button.style.cursor = "pointer";
    button.style.zIndex = "2147483000";
    var rgb = /^#[0-9a-f]{6}$/i.test(colour)
      ? [1, 3, 5].map(function (i) {
          var v = parseInt(colour.slice(i, i + 2), 16) / 255;
          return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
        })
      : [0, 0, 0];
    button.style.color =
      0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2] > 0.179
        ? "var(--ink-dark)"
        : "var(--ink-light)";
    button.style.fontSize = "1.35rem";
    button.style.lineHeight = "1";
  }

  // --- iframe ------------------------------------------------------------

  var frame = null;

  function createFrame() {
    frame = document.createElement("iframe");
    frame.className = "chatbot-widget-frame";
    frame.title = "Chat with our assistant";
    // Sandboxed per docs/09: scripts and forms run, the frame keeps its own
    // origin (so the public API stays same-origin and cookie-free), and the
    // customer page cannot script the frame beyond the message channel.
    frame.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms");
    frame.setAttribute("data-testid", "widget-frame");
    frame.setAttribute("inert", "");
    frame.setAttribute("aria-hidden", "true");
    document.body.appendChild(frame);
    // location.hostname of the EMBEDDING page (not the frame): the page host
    // travels to the frame, which reports it as page_origin so the server can
    // enforce the bot's allowed-domains list. Defence signal only (docs/06):
    // a non-browser client can spoof it; the frame CSP is the browser guard.
    var sourceUrl =
      frameBase +
      "/widget/frame?locator=" +
      encodeURIComponent(locator) +
      "&host=" +
      encodeURIComponent(window.location.hostname || "") +
      "&v=" +
      VERSION;
    frame.src = sourceUrl;
    positionFrame();
    // Commit the closed styles before the first opening transition.
    frame.getBoundingClientRect();
  }

  function positionFrame() {
    if (!frame) return;
    var right = state.brand.position !== "left";
    frame.dataset.position = right ? "right" : "left";
    frame.style[right ? "right" : "left"] = window.innerWidth <= 480 ? "0.5rem" : "1.25rem";
    frame.style[right ? "left" : "right"] = "auto";
    frame.style.bottom = window.innerWidth <= 480 ? "0" : "5rem";
  }

  function toggleFrame(shown) {
    if (!frame) return;
    frame.toggleAttribute("data-open", shown);
    frame.toggleAttribute("inert", !shown);
    frame.setAttribute("aria-hidden", String(!shown));
  }

  function open() {
    if (!frame) createFrame();
    toggleFrame(true);
    state.opened = true;
    button.setAttribute("aria-expanded", "true");
    button.setAttribute("aria-label", "Close chat");
  }

  function close() {
    toggleFrame(false);
    state.opened = false;
    button.setAttribute("aria-expanded", "false");
    button.setAttribute("aria-label", "Open chat");
    button.focus();
  }

  // --- message channel -------------------------------------------------------

  window.addEventListener("message", function (event) {
    if (event.origin !== frameBase) return;
    var data = event.data || {};
    if (data.type === "chatbot:ready") {
      if (event.source) {
        event.source.postMessage(
          { type: "chatbot:locator", locator: locator },
          { targetOrigin: frameBase }
        );
      }
    } else if (data.type === "chatbot:brand") {
      state.brand.colour = data.colour || state.brand.colour;
      state.brand.position = data.position || state.brand.position;
      state.brand.dir = data.dir || state.brand.dir;
      styleButton();
      positionFrame();
    } else if (data.type === "chatbot:close") {
      close();
    }
  });

  window.addEventListener("resize", positionFrame);

  // --- styles ----------------------------------------------------------------

  var css = document.createElement("style");
  css.textContent =
    widgetTokens +
    ".chatbot-widget-button{transition:transform var(--ease),background var(--ease)}" +
    ".chatbot-widget-button:hover{transform:translateY(-2px)}" +
    ".chatbot-widget-button:active{transform:scale(.96)}" +
    ".chatbot-widget-button:focus-visible{outline:3px solid var(--focus);outline-offset:3px}" +
    ".chatbot-widget-frame{position:fixed;bottom:5rem;border:0;border-radius:var(--radius);" +
    "opacity:0;visibility:hidden;pointer-events:none;transform:translateY(.55rem) scale(.97);" +
    "transform-origin:bottom right;" +
    "transition:opacity var(--ease),transform var(--ease),visibility 0s linear 160ms;}" +
    ".chatbot-widget-frame[data-position=left]{transform-origin:bottom left}" +
    ".chatbot-widget-frame[data-open]{opacity:1;visibility:visible;pointer-events:auto;transform:none;" +
    "transition:opacity var(--ease),transform 280ms cubic-bezier(.2,.8,.25,1.15),visibility 0s}" +
    ".chatbot-widget-frame{" +
    "box-shadow:var(--shadow);z-index:2147483000;background:var(--surface);" +
    "overflow:hidden;width:min(23.5rem, calc(100vw - 2.5rem));" +
    // Panel height: 640px cap, a readable 320px floor, never taller than the
    // space above the bubble (bottom 5rem + 1rem top margin).
    "height:clamp(320px, calc(100vh - 7rem), 640px);height:clamp(320px, calc(100dvh - 7rem), 640px);" +
    "max-height:calc(100vh - 6rem);max-height:calc(100dvh - 6rem)}" +
    "@media (max-width: 480px)" +
    "{.chatbot-widget-frame{bottom:0;width:calc(100vw - 1rem);border-radius:var(--radius) var(--radius) 0 0;" +
    "height:clamp(320px, calc(100vh - 1rem), 640px);height:clamp(320px, calc(100dvh - 1rem), 640px);" +
    "max-height:calc(100vh - 1rem);max-height:calc(100dvh - 1rem)}}" +
    "@media (prefers-reduced-motion: reduce){" +
    ".chatbot-widget-button,.chatbot-widget-button:hover,.chatbot-widget-button:active," +
    ".chatbot-widget-frame,.chatbot-widget-frame[data-open]{transition:none;transform:none}}";
  document.head.appendChild(css);
  styleButton();
})();
