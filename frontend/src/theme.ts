import { useSyncExternalStore } from "react";

export type ThemePref = "dark" | "light" | "system";
export const THEME_KEY = "theme";
const DARK_QUERY = "(prefers-color-scheme: dark)";
const listeners = new Set<() => void>();

/** The saved preference; a missing or garbage value is Dark. */
export function readTheme(): ThemePref {
  try {
    const v = localStorage.getItem(THEME_KEY);
    return v === "light" || v === "system" || v === "dark" ? v : "dark";
  } catch {
    return "dark";
  }
}

const systemIsDark = () => (typeof matchMedia === "function" ? matchMedia(DARK_QUERY).matches : true);

/** Sets `data-theme` on <html> to the resolved theme (dark or light), and the browser chrome colour to match. */
export function applyTheme(pref: ThemePref = readTheme()): "dark" | "light" {
  const resolved = pref === "system" ? (systemIsDark() ? "dark" : "light") : pref;
  document.documentElement.setAttribute("data-theme", resolved);
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", resolved === "dark" ? "#090b14" : "#f2f3f7");
  return resolved;
}

export function setTheme(pref: ThemePref) {
  try {
    localStorage.setItem(THEME_KEY, pref);
  } catch {
    /* private mode: the theme still applies for this session */
  }
  applyTheme(pref);
  listeners.forEach((l) => l());
}

/** Applies the saved theme now and follows the OS while the preference is System. Call once, before first render. */
export function initTheme() {
  applyTheme();
  if (typeof matchMedia === "function") {
    matchMedia(DARK_QUERY).addEventListener("change", () => {
      if (readTheme() === "system") applyTheme("system");
    });
  }
}

export function useThemePref(): ThemePref {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    readTheme,
  );
}
