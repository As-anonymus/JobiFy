import { useCallback, useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";

export interface Pos {
  x: number;
  y: number;
}

const KEY = "chat-bubble-pos";
const MARGIN = 12;
const DRAG_PX = 6;

/** Lowest y the element may reach: above the mobile tab bar when there is one, else the window's bottom. */
function floor(size: number): number {
  const tabs = document.querySelector(".tabs")?.getBoundingClientRect();
  const bottom = tabs && tabs.height > 0 ? tabs.top : window.innerHeight;
  return bottom - size - MARGIN;
}

/** Keeps the element inside the window (and above the tab bar). */
export function clamp(p: Pos, size: number): Pos {
  const maxX = window.innerWidth - size - MARGIN;
  return {
    x: Math.min(Math.max(p.x, MARGIN), Math.max(MARGIN, maxX)),
    y: Math.min(Math.max(p.y, MARGIN), Math.max(MARGIN, floor(size))),
  };
}

/** Snaps to the nearer left/right edge, keeping the height. */
export function snap(p: Pos, size: number): Pos {
  const left = p.x + size / 2 < window.innerWidth / 2;
  return clamp({ x: left ? MARGIN : window.innerWidth - size - MARGIN, y: p.y }, size);
}

function load(): Pos | null {
  try {
    const p = JSON.parse(localStorage.getItem(KEY) ?? "null");
    return p && typeof p.x === "number" && typeof p.y === "number" ? p : null;
  } catch {
    return null;
  }
}

/**
 * Drag-by-hand for a fixed-position element of `size` px. `pos` is null until first moved (the CSS
 * default applies). A press that moves less than a few pixels stays a tap: `wasDragged()` says
 * whether the click that follows a press should be ignored. Saved in localStorage.
 */
export function useDragPosition(size: number) {
  const [pos, setPos] = useState<Pos | null>(() => {
    const p = load();
    return p ? clamp(p, size) : null;
  });
  const [dragging, setDragging] = useState(false);
  const start = useRef<{ px: number; py: number; x: number; y: number; moved: boolean } | null>(null);
  const dragged = useRef(false);

  useEffect(() => {
    const onResize = () => setPos((p) => (p ? snap(p, size) : p));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [size]);

  const onPointerDown = useCallback((e: ReactPointerEvent<HTMLElement>) => {
    if (e.button !== 0) return;
    const r = e.currentTarget.getBoundingClientRect();
    start.current = { px: e.clientX, py: e.clientY, x: r.left, y: r.top, moved: false };
    dragged.current = false;
    e.currentTarget.setPointerCapture?.(e.pointerId);
  }, []);

  const onPointerMove = useCallback(
    (e: ReactPointerEvent<HTMLElement>) => {
      const s = start.current;
      if (!s) return;
      const dx = e.clientX - s.px;
      const dy = e.clientY - s.py;
      if (!s.moved && Math.hypot(dx, dy) < DRAG_PX) return;
      if (!s.moved) {
        s.moved = true;
        setDragging(true);
      }
      setPos(clamp({ x: s.x + dx, y: s.y + dy }, size));
    },
    [size],
  );

  const onPointerUp = useCallback(
    (e: ReactPointerEvent<HTMLElement>) => {
      const s = start.current;
      start.current = null;
      e.currentTarget.releasePointerCapture?.(e.pointerId);
      if (!s?.moved) return;
      dragged.current = true;
      setDragging(false);
      setPos((p) => {
        if (!p) return p;
        const snapped = snap(p, size);
        try {
          localStorage.setItem(KEY, JSON.stringify(snapped));
        } catch {
          /* private mode: position just isn't remembered */
        }
        return snapped;
      });
    },
    [size],
  );

  /** True once, right after a drag: the click it produces should not toggle anything. */
  const wasDragged = useCallback(() => {
    const d = dragged.current;
    dragged.current = false;
    return d;
  }, []);

  return { pos, dragging, wasDragged, handlers: { onPointerDown, onPointerMove, onPointerUp, onPointerCancel: onPointerUp } };
}
