import { useCallback, useRef } from "react";
import { canAnimate } from "./Sheet";

/**
 * Rows taken out of this list (Skip, Dismiss, Mark applied) fold shut and fade over 200ms instead of vanishing.
 * A MutationObserver sees React remove a row; the row (which React has let go of) goes back in its old place as a
 * stand-in nobody can touch or read, folds, and is dropped. Bulk changes (a filter switch: more than two rows at
 * once, or rows added alongside) and rows React only moved are left alone. Never in tests (jsdom has no Web Animations) or with reduced motion.
 */
export function useCollapseExit<T extends HTMLElement>() {
  const obs = useRef<MutationObserver | null>(null);
  return useCallback((list: T | null) => {
    obs.current?.disconnect();
    obs.current = null;
    if (!list || !canAnimate(list)) return;
    const mo = new MutationObserver((records) => {
      const gone: { row: HTMLElement; next: Node | null }[] = [];
      // Rows added in the same change mean the list was swapped (a segment or filter), not a row taken out.
      if (records.some((r) => [...r.addedNodes].some((n) => n instanceof HTMLElement && !n.dataset.ghost))) return;
      for (const r of records) {
        r.removedNodes.forEach((n) => {
          if (n instanceof HTMLElement && !n.isConnected && !n.dataset.ghost) gone.push({ row: n, next: r.nextSibling });
        });
      }
      if (gone.length === 0 || gone.length > 2 || !list.isConnected) return;
      for (const { row, next } of gone) {
        row.dataset.ghost = "1";
        row.setAttribute("aria-hidden", "true");
        row.setAttribute("inert", "");
        row.style.pointerEvents = "none";
        row.style.overflow = "hidden";
        list.insertBefore(row, next && next.parentNode === list ? next : null);
        const h = row.offsetHeight;
        const drop = () => row.remove();
        const a = row.animate(
          [
            { height: `${h}px`, opacity: 1 },
            { height: "0px", opacity: 0, paddingTop: "0px", paddingBottom: "0px", borderTopWidth: "0px" },
          ],
          { duration: 200, easing: "cubic-bezier(.4,0,1,1)", fill: "forwards" },
        );
        a.finished.then(drop, drop);
        setTimeout(drop, 400); // a cancelled animation still never leaves a stand-in behind
      }
    });
    mo.observe(list, { childList: true });
    obs.current = mo;
  }, []);
}
