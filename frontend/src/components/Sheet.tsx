import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";

const FOCUSABLE =
  'a[href], area[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** Open sheets, oldest first: only the last one answers Escape. */
const stack: object[] = [];

/** Sets `inert` and `aria-hidden` on every child of body except `keep`; returns a function that undoes exactly that. */
function hideSiblings(keep: Element): () => void {
  const saved = [...document.body.children]
    .filter((el) => el !== keep)
    .map((el) => ({ el, inert: el.hasAttribute("inert"), aria: el.getAttribute("aria-hidden") }));
  for (const { el } of saved) {
    el.setAttribute("inert", "");
    el.setAttribute("aria-hidden", "true");
  }
  return () => {
    for (const { el, inert, aria } of saved) {
      if (!inert) el.removeAttribute("inert");
      if (aria === null) el.removeAttribute("aria-hidden");
      else el.setAttribute("aria-hidden", aria);
    }
  };
}

/**
 * A modal bottom sheet (a centred dialog at 900px and wider), in its own root under body. While open:
 * Tab stays inside it, the page cannot scroll and is inert, and Escape or a tap on the backdrop closes it.
 * Stacked sheets close one at a time, top first.
 */
export function Sheet({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  const titleId = useId();
  const panel = useRef<HTMLDivElement>(null);
  const [root] = useState(() => document.createElement("div"));
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });

  useLayoutEffect(() => {
    if (!open) return;
    const token = {};
    stack.push(token);
    const before = document.activeElement as HTMLElement | null;
    document.body.appendChild(root);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const unhide = hideSiblings(root);
    panel.current?.focus();
    // Fallback for when focus has left the panel (e.g. to body): only the top sheet acts.
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented && stack[stack.length - 1] === token) close.current();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      stack.splice(stack.indexOf(token), 1);
      unhide();
      document.body.style.overflow = overflow;
      root.remove();
      before?.focus?.();
    };
  }, [open, root]);

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "Escape") {
      // Handled here so a sheet underneath (an ancestor in React's tree) and the window fallback stay closed.
      e.preventDefault();
      e.stopPropagation();
      close.current();
      return;
    }
    if (e.key !== "Tab" || !panel.current) return;
    e.stopPropagation(); // an outer sheet must not re-handle Tab from an inner one
    const items = [...panel.current.querySelectorAll<HTMLElement>(FOCUSABLE)];
    const first = items[0];
    const last = items[items.length - 1];
    const active = document.activeElement;
    if (!first) {
      e.preventDefault();
      panel.current.focus();
    } else if (e.shiftKey && (active === first || active === panel.current)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && active === last) {
      e.preventDefault();
      first.focus();
    }
  };

  if (!open) return null;
  return createPortal(
    <div className="sheet-backdrop" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={panel} className="bsheet" role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1} onKeyDown={onKeyDown}>
        <div className="grab" aria-hidden="true" />
        <h3 id={titleId} className="bsheet-title">{title}</h3>
        {children}
      </div>
    </div>,
    root,
  );
}
