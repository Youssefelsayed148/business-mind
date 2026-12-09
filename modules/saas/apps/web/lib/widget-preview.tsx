"use client";

import {
  useCallback,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
} from "react";
import { createPortal } from "react-dom";

import { Icon } from "@/lib/icons";
import { WidgetAvatar } from "@/lib/widget-avatar";
import { widgetStyles } from "@/lib/widget-styles";
import {
  brandInk,
  DEFAULT_BRAND,
  inkFor,
  isHex,
  launcherColour,
  themeStyleVars,
  themeVariant,
  type WidgetTheme,
} from "@/lib/widget-theme";

// These mirror the embedded widget scopes in tokens.css, independent of dashboard mode.
const DARK_TOKENS =
  "--bg:#0b1018;--surface:#111925;--surface-raised:#172231;--text:#edf3fa;--muted:#a3b2c6;--border:#2b3a4e;--accent:#8aafff;--danger:#ffaaa5;--danger-soft:#382022;--warning:#f2ce8e;--focus:#b9d0ff;--radius:16px;--radius-sm:9px;--font:ui-sans-serif,system-ui,-apple-system,'Segoe UI',sans-serif;--ink-light:#ffffff;--ink-dark:#000000;color-scheme:dark";
const LIGHT_TOKENS =
  "--bg:#f3f6fb;--surface:#ffffff;--surface-raised:#edf2f9;--text:#19263a;--muted:#52647c;--border:#cbd6e5;--accent:#2459b4;--danger:#a62631;--danger-soft:#fff0f0;--warning:#745015;--focus:#2459b4;--radius:16px;--radius-sm:9px;--font:ui-sans-serif,system-ui,-apple-system,'Segoe UI',sans-serif;--ink-light:#ffffff;--ink-dark:#000000;color-scheme:light";

const PREVIEW_DOCUMENT =
  "<!doctype html><html><head><meta charset='utf-8'></head><body></body></html>";

const COPY = {
  en: {
    caption: "Website assistant",
    placeholder: "Type your message…",
    send: "Send",
    question: "What are your opening hours?",
    reply: "This is a sample reply.",
    welcome: "Hello! How can I help?",
    close: "Close chat",
  },
  ar: {
    caption: "مساعد الموقع",
    placeholder: "اكتب رسالتك…",
    send: "إرسال",
    question: "ما هي ساعات العمل؟",
    reply: "هذا ردّ تجريبي.",
    welcome: "أهلاً بك! كيف أستطيع مساعدتك؟",
    close: "إغلاق المحادثة",
  },
};

export default function WidgetPreview({
  theme,
  colour,
  lang,
  name,
  welcome,
  avatar,
  position,
  openingQuestions,
}: {
  theme?: WidgetTheme;
  colour: string;
  lang: "en" | "ar";
  name: string;
  welcome: string;
  avatar: string;
  position: "left" | "right";
  openingQuestions: string[];
}) {
  const [scheme, setScheme] = useState<"light" | "dark">("light");
  const [previewBody, setPreviewBody] = useState<HTMLElement | null>(null);
  const [open, setOpen] = useState(true);
  const [draft, setDraft] = useState("");
  const [messages, setMessages] = useState<string[]>([]);
  const launcherRef = useRef<HTMLButtonElement>(null);
  const threadRef = useRef<HTMLElement>(null);
  const bindPreviewDocument = useCallback((frame: HTMLIFrameElement | null) => {
    setPreviewBody(frame?.contentDocument?.body ?? null);
  }, []);
  const brand = isHex(colour) ? colour : DEFAULT_BRAND;
  const launcher = launcherColour(theme, brand);
  const t = COPY[lang];
  const showQuestions = !messages.length && openingQuestions.length > 0;

  function send(text: string) {
    if (!text.trim()) return;
    setMessages((current) => [...current, text.trim()]);
    setDraft("");
    requestAnimationFrame(() => {
      const thread = threadRef.current;
      if (thread) thread.scrollTop = thread.scrollHeight;
    });
  }

  function close() {
    setOpen(false);
    launcherRef.current?.focus({ preventScroll: true });
  }

  return (
    <section
      id="live-preview"
      aria-labelledby="live-preview-title"
      className="widget-preview"
      data-testid="widget-preview"
    >
      <header className="widget-preview-top">
        <h3 id="live-preview-title">Live preview</h3>
        <div
          className="widget-preview-scheme"
          role="group"
          aria-label="Preview mode"
        >
          {(["light", "dark"] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              className="quiet-button"
              aria-pressed={scheme === mode}
              onClick={() => setScheme(mode)}
            >
              {mode === "light" ? "Light page" : "Dark page"}
            </button>
          ))}
        </div>
      </header>
      <iframe
        id="widget-preview-frame"
        ref={bindPreviewDocument}
        title="Widget preview"
        sandbox="allow-same-origin allow-forms"
        srcDoc={PREVIEW_DOCUMENT}
        hidden={!open}
        onLoad={(event) => bindPreviewDocument(event.currentTarget)}
        className="widget-preview-frame"
        data-testid="widget-preview-frame"
      />
      {previewBody &&
        createPortal(
          <>
            <style>{`:root{${scheme === "dark" ? DARK_TOKENS : LIGHT_TOKENS}}
              *{box-sizing:border-box}
              body{margin:0;overflow:hidden;background:var(--bg);color:var(--text);font:inherit}
              button,input{font:inherit}
              ${widgetStyles}`}</style>
            <div
              className="widget-frame"
              data-widget-variant={themeVariant(theme)}
              lang={lang}
              dir={lang === "ar" ? "rtl" : "ltr"}
              style={
                {
                  "--widget-brand": brand,
                  "--widget-ink": brandInk(brand),
                  ...themeStyleVars(theme),
                } as CSSProperties
              }
              onKeyDown={(event) => {
                if (event.key === "Escape") close();
              }}
            >
              <header className="widget-header">
                <WidgetAvatar url={avatar} />
                <span className="widget-title">{name}</span>
                <span className="widget-header-caption">{t.caption}</span>
                <button
                  type="button"
                  className="widget-close"
                  aria-label={t.close}
                  onClick={close}
                >
                  <Icon name="close" size={17} />
                </button>
              </header>
              <main
                className="widget-thread"
                ref={threadRef}
                aria-live="polite"
              >
                <ul className="widget-turns">
                  <li className="widget-bubble" dir="auto">
                    {welcome || t.welcome}
                  </li>
                  {!showQuestions &&
                    (messages.length ? messages : [t.question]).map(
                      (message, index) => (
                        <li className="widget-preview-turn" key={index}>
                          <div className="widget-bubble visitor" dir="auto">
                            {message}
                          </div>
                          <div className="widget-bubble" dir="auto">
                            {t.reply}
                          </div>
                        </li>
                      ),
                    )}
                </ul>
                {showQuestions && (
                  <div className="widget-chips">
                    {openingQuestions.slice(0, 6).map((question, index) => (
                      <button
                        type="button"
                        className="widget-chip"
                        key={index}
                        onClick={() => send(question)}
                      >
                        {question}
                      </button>
                    ))}
                  </div>
                )}
              </main>
              <form
                className="widget-composer"
                onSubmit={(event: FormEvent) => {
                  event.preventDefault();
                  send(draft);
                }}
              >
                <input
                  dir="auto"
                  value={draft}
                  maxLength={1000}
                  placeholder={t.placeholder}
                  aria-label={t.placeholder}
                  onChange={(event) => setDraft(event.target.value)}
                />
                <button type="submit" disabled={!draft.trim()}>
                  <Icon name="send" size={15} />
                  {t.send}
                </button>
              </form>
            </div>
          </>,
          previewBody,
        )}
      <div className="widget-preview-launcher-row" data-position={position}>
        <button
          type="button"
          ref={launcherRef}
          className="widget-preview-launcher"
          data-testid="widget-preview-launcher"
          aria-controls="widget-preview-frame"
          aria-expanded={open}
          aria-label={open ? "Close preview chat" : "Open preview chat"}
          style={{ background: launcher, color: inkFor(launcher) }}
          onClick={() => setOpen((current) => !current)}
        >
          💬
        </button>
        <span className="muted">Launcher on the website</span>
      </div>
    </section>
  );
}
