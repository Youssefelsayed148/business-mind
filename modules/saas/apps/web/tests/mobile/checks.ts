import type { Page } from "@playwright/test";

/** Smallest height (px) of a touch control; the plan asks for 44. */
export const TAP_MIN = 44;
/** Smallest text size (px) of an input; below this iOS zooms the page on focus. */
export const INPUT_FONT_MIN = 16;

export type CheckCode = "page-overflow" | "input-font" | "off-screen" | "tap-target" | "text-clipped";

export interface Finding {
  code: CheckCode;
  detail: string;
}

/**
 * Measures one rendered page. Runs inside the browser.
 * - page-overflow: the document is wider than the screen (sideways page scroll).
 * - input-font: a visible input, select or textarea has text under 16 px.
 * - off-screen: a visible control sits partly outside the screen horizontally and its
 *   scroll container is not marked `data-scroll-ok` (a swipeable row that shows an edge cue).
 * - tap-target: a visible control is shorter than 44 px.
 * - text-clipped: visible text sits partly outside the screen or outside a box that hides its overflow,
 *   so part of a word or label cannot be read (not in a swipeable row, not an intended ellipsis).
 */
export async function measure(page: Page): Promise<Finding[]> {
  return page.evaluate(
    ({ tapMin, fontMin }) => {
      const out: { code: string; detail: string }[] = [];
      const vw = document.documentElement.clientWidth;
      const doc = document.documentElement;

      const label = (el: Element): string => {
        const e = el as HTMLElement;
        const text = (e.getAttribute("aria-label") || e.innerText || e.getAttribute("placeholder") ||
          e.getAttribute("name") || e.getAttribute("href") || "").trim().replace(/\s+/g, " ").slice(0, 40);
        const cls = (e.className && typeof e.className === "string" ? e.className : "")
          .split(/\s+/).filter(Boolean).slice(0, 2).join(".");
        return `${el.tagName.toLowerCase()}${cls ? "." + cls : ""}${text ? ` "${text}"` : ""}`;
      };
      const visible = (el: Element): boolean => {
        const e = el as HTMLElement;
        if (!e.checkVisibility({ checkVisibilityCSS: true })) return false;
        const r = e.getBoundingClientRect();
        if (r.width < 2 || r.height < 2) return false;
        // clip-based screen-reader-only text is not a control
        return true;
      };
      const scrollOk = (el: Element): boolean => {
        for (let p = el.parentElement; p; p = p.parentElement) {
          if (p.hasAttribute("data-scroll-ok")) return true;
        }
        return false;
      };
      // True when an ancestor scrolls sideways (so the control is reachable by swiping, but
      // still counts as off screen unless that ancestor is marked data-scroll-ok).
      const inClip = (el: Element): boolean => {
        for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
          if (p.classList.contains("workspace-content")) continue; // the page itself
          const s = getComputedStyle(p);
          if (/(auto|scroll|hidden|clip)/.test(s.overflowX) && p.scrollWidth > p.clientWidth + 1) {
            const r = p.getBoundingClientRect();
            const er = el.getBoundingClientRect();
            if (er.right > r.right + 1 || er.left < r.left - 1) return true;
          }
        }
        return false;
      };

      // 1. page overflow, with the widest culprits that are not inside a scroll box
      // The signed-in pages scroll inside .workspace-content, so its width counts as the page's.
      const wc = document.querySelector(".workspace-content");
      const sw = Math.max(doc.scrollWidth, document.body.scrollWidth, wc ? wc.scrollWidth : 0);
      if (sw > vw + 1) {
        const culprits: { el: Element; right: number }[] = [];
        const fixedUp = (el: Element): boolean => {
          for (let p: Element | null = el; p && p !== document.body; p = p.parentElement) {
            if (getComputedStyle(p).position === "fixed") return true;
          }
          return false;
        };
        document.querySelectorAll("body *").forEach((el) => {
          const r = el.getBoundingClientRect();
          // Fixed elements (assistant button) follow a wide page; they are not its cause.
          if (fixedUp(el)) return;
          if (r.right > vw + 1 && !inClip(el)) culprits.push({ el, right: r.right });
          // Text that runs past its own box (a long unbroken word or address).
          const h = el as HTMLElement;
          if (h.scrollWidth > h.clientWidth + 1 && h.clientWidth > 0 && getComputedStyle(h).overflowX === "visible" &&
              r.left + h.scrollWidth > vw + 1 && !inClip(el)) {
            culprits.push({ el, right: r.left + h.scrollWidth });
          }
        });
        culprits.sort((a, b) => b.right - a.right);
        const names = culprits.slice(0, 3).map((c) => `${label(c.el)} (right ${Math.round(c.right)})`);
        out.push({ code: "page-overflow", detail: `page is ${sw} px wide on a ${vw} px screen; ${names.join(" | ")}` });
      }

      // 2. input font size
      document.querySelectorAll("input, select, textarea").forEach((el) => {
        const i = el as HTMLInputElement;
        if (["hidden", "checkbox", "radio", "range", "color", "file", "submit", "button", "image"].includes(i.type)) return;
        if (!visible(el)) return;
        const size = parseFloat(getComputedStyle(el).fontSize);
        if (size < fontMin - 0.01) out.push({ code: "input-font", detail: `${label(el)} is ${size} px` });
      });

      // 3. controls off screen / 4. tap targets
      const controls = document.querySelectorAll(
        "button, a[href], input, select, textarea, [role=button], [role=tab], [role=menuitem], [role=switch], [role=checkbox], [role=link]",
      );
      controls.forEach((el) => {
        const i = el as HTMLInputElement;
        if (i.type === "hidden") return;
        // Hidden from people and screen readers on purpose (the sign-up honeypot).
        if (el.closest('[aria-hidden="true"]')) return;
        // Visually hidden inputs (switches, file inputs) are measured through their label.
        if (!visible(el)) return;
        let r = el.getBoundingClientRect();
        // A checkbox or radio is tapped through its label: measure the label when there is one.
        if ((i.type === "checkbox" || i.type === "radio") && i.labels && i.labels.length > 0) {
          r = i.labels[0].getBoundingClientRect();
        }
        const style = getComputedStyle(el);
        if ((r.left < -1 || r.right > vw + 1) && !scrollOk(el)) {
          out.push({ code: "off-screen", detail: `${label(el)} at ${Math.round(r.left)}..${Math.round(r.right)} of ${vw}` });
          return;
        }
        // Inline links inside running text are exempt from the size rule.
        const inline = el.tagName === "A" && style.display === "inline";
        if (!inline && r.height < tapMin - 0.5 && !el.closest("[data-tap-ok]")) {
          out.push({ code: "tap-target", detail: `${label(el)} is ${Math.round(r.width)}x${Math.round(r.height)} px` });
        }
      });
      // 5. text cut off by the screen edge or by a box that hides overflow
      const seen = new Set<Element>();
      document.querySelectorAll("body *").forEach((el) => {
        const h = el as HTMLElement;
        const ownText = Array.from(h.childNodes).some((n) => n.nodeType === 3 && (n.textContent || "").trim().length > 0);
        if (!ownText || !visible(el) || el.closest('[aria-hidden="true"]') || scrollOk(el)) return;
        if (getComputedStyle(h).getPropertyValue("-webkit-line-clamp") !== "none") return;
        for (let p: Element | null = el; p && p !== document.body; p = p.parentElement) {
          const ps = getComputedStyle(p);
          if (ps.position === "fixed") return;
          if (ps.textOverflow === "ellipsis") return; // shortened with "..." on purpose
          const pr = p.getBoundingClientRect();
          if (pr.width < 2 || pr.height < 2) return; // screen-reader-only text
          if (ps.clipPath !== "none" || /rect\(/.test(ps.clip)) return; // visually hidden on purpose
        }
        // Measure the text itself, not the box: a wrapped line box can be wider than its text.
        const range = document.createRange();
        range.selectNodeContents(h);
        const rects = Array.from(range.getClientRects()).filter((r) => r.width > 1 && r.height > 1);
        if (rects.length === 0) return;
        const left = Math.min(...rects.map((r) => r.left));
        const right = Math.max(...rects.map((r) => r.right));
        let clipped = right > vw + 1 || left < -1;
        for (let p = el.parentElement; p && !clipped && p !== document.body; p = p.parentElement) {
          if (/(hidden|clip|auto|scroll)/.test(getComputedStyle(p).overflowX)) {
            const pr = p.getBoundingClientRect();
            if (right > pr.right + 1 || left < pr.left - 1) clipped = true;
          }
        }
        if (clipped && !seen.has(el)) {
          seen.add(el);
          out.push({ code: "text-clipped", detail: `${label(el)} text spans ${Math.round(left)}..${Math.round(right)} of ${vw}` });
        }
      });
      return out;
    },
    { tapMin: TAP_MIN, fontMin: INPUT_FONT_MIN },
  ) as Promise<Finding[]>;
}
