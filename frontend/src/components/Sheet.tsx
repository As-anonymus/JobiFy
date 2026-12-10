import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";

const FOCUSABLE =
  'a[href], area[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** An open sheet: its root under body, and where focus goes when it closes. */
interface Entry {
  root: HTMLElement;
  before: HTMLElement | null;
}

/** Open sheets in the order they opened: the last one is on top. */
const stack: Entry[] = [];

/** Body children with this attribute (the toast host) stay live while a sheet is open. */
export const MODAL_EXEMPT = "data-modal-exempt";

type Attrs = { inert: boolean; aria: string | null };
/** The modal lock, taken when the first sheet opens and given back when the last closes: body's overflow,
 * and the original `inert` / `aria-hidden` of each body child the lock has touched. */
let saved: { overflow: string; attrs: Map<Element, Attrs> } | null = null;

function restore(el: Element, orig: Attrs) {
  if (orig.inert) el.setAttribute("inert", "");
  else el.removeAttribute("inert");
  if (orig.aria === null) el.removeAttribute("aria-hidden");
  else el.setAttribute("aria-hidden", orig.aria);
}

/** Makes body match the stack: sheet roots sit in stack order (so the top one paints last) and only the
 * top sheet's root is live; with no sheets, all is as it was. */
function applyLock() {
  if (!saved) return;
  if (stack.length === 0) {
    for (const [el, orig] of saved.attrs) restore(el, orig);
    document.body.style.overflow = saved.overflow;
    saved = null;
    return;
  }
  let prev: Element | null = null;
  for (const { root } of stack) {
    // Move a root only when it is out of order: moving an element drops the focus inside it.
    if (prev && !(prev.compareDocumentPosition(root) & Node.DOCUMENT_POSITION_FOLLOWING)) document.body.appendChild(root);
    prev = root;
  }
  const top = stack[stack.length - 1].root;
  for (const el of document.body.children) {
    if (el.hasAttribute(MODAL_EXEMPT)) continue;
    if (!saved.attrs.has(el)) saved.attrs.set(el, { inert: el.hasAttribute("inert"), aria: el.getAttribute("aria-hidden") });
    if (el === top) restore(el, saved.attrs.get(el)!);
    else {
      el.setAttribute("inert", "");
      el.setAttribute("aria-hidden", "true");
    }
  }
}

function pushSheet(entry: Entry) {
  if (!saved) {
    saved = { overflow: document.body.style.overflow, attrs: new Map() };
    document.body.style.overflow = "hidden";
  }
  stack.push(entry);
  applyLock();
}

/** Takes `entry` out wherever it sits, so the order sheets are torn down in does not matter. */
function popSheet(entry: Entry) {
  const i = stack.indexOf(entry);
  if (i < 0) return;
  stack.splice(i, 1);
  // If the sheet above was opened from inside this one, its focus target is going away: hand it this one's.
  if (i < stack.length && stack[i].before && entry.root.contains(stack[i].before)) stack[i].before = entry.before;
  if (saved) {
    const orig = saved.attrs.get(entry.root);
    if (orig) restore(entry.root, orig);
    saved.attrs.delete(entry.root);
  }
  entry.root.remove();
  applyLock();
}

/**
 * A modal bottom sheet (a centred dialog at 900px and wider), in its own root under body. While open:
 * Tab stays inside it, the page cannot scroll and is inert, and Escape or a tap on the backdrop closes it.
 * Stacked sheets close one at a time, top first; only the top (most recently opened) one is live.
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
    const entry: Entry = { root, before: document.activeElement as HTMLElement | null };
    document.body.appendChild(root);
    pushSheet(entry);
    panel.current?.focus();
    // Fallback for when focus has left the panel (e.g. to body): only the top sheet acts.
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented && stack[stack.length - 1] === entry) close.current();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      const wasTop = stack[stack.length - 1] === entry;
      popSheet(entry);
      if (wasTop) entry.before?.focus?.();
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
