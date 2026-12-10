import { useCallback, useEffect, useLayoutEffect, useRef, useState, type UIEvent } from "react";
import { useLocation, useSearchParams } from "react-router-dom";

export function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

/**
 * A screen's choices kept in the URL's search params, so Back from a job returns to them. Writes replace
 * the history entry (a choice is not a step Back walks through). A null or empty value removes the param.
 */
export function useUrlParams(): [URLSearchParams, (changes: Record<string, string | null>) => void] {
  const [params, setParams] = useSearchParams();
  const update = useCallback(
    (changes: Record<string, string | null>) =>
      setParams(
        (p) => {
          for (const [key, value] of Object.entries(changes)) {
            if (value === null || value === "") p.delete(key);
            else p.set(key, value);
          }
          return p;
        },
        { replace: true },
      ),
    [setParams],
  );
  return [params, update];
}

/**
 * A search box kept in the URL's `key` param. The box shows what is typed at once; the URL follows once
 * typing pauses for `ms` (Safari limits how often a page may replace its history entry). A change to the
 * param from elsewhere (a tab tap back to a bare list) resets the box. Returns the text, its setter and
 * the settled (debounced) text.
 */
export function useUrlText(key: string, ms = 300): [string, (text: string) => void, string] {
  const [params, update] = useUrlParams();
  const fromUrl = params.get(key) ?? "";
  const [text, setText] = useState(fromUrl);
  const settled = useDebounced(text, ms);
  const written = useRef(fromUrl);
  useEffect(() => {
    if (fromUrl === written.current) return;
    written.current = fromUrl;
    setText(fromUrl);
  }, [fromUrl]);
  useEffect(() => {
    if (settled === written.current) return;
    written.current = settled;
    update({ [key]: settled });
  }, [settled]); // eslint-disable-line react-hooks/exhaustive-deps
  return [text, setText, settled];
}

const scrollTops = new Map<string, number>();

/**
 * Remembers how far a `.screen` was scrolled for this history entry and puts it back when the screen
 * returns to it (Back from a job). `ready`: the list has rendered, so there is something to scroll.
 */
export function useScrollMemory<T extends HTMLElement>(ready: boolean) {
  const { key } = useLocation();
  const ref = useRef<T>(null);
  const restored = useRef(false);
  useLayoutEffect(() => {
    if (!ready || restored.current) return;
    restored.current = true;
    const top = scrollTops.get(key);
    if (top && ref.current) ref.current.scrollTop = top;
  }, [ready, key]);
  const onScroll = (e: UIEvent<T>) => {
    scrollTops.set(key, e.currentTarget.scrollTop);
  };
  return { ref, onScroll };
}
