import { Moon, Sun } from "lucide-react";
import { setTheme, useThemePref } from "../theme";

/** The phone's top app bar: the JobiFy mark, name and version, and a one-tap light/dark switch
 * (Profile › App keeps the full Dark / Light / System choice). Wide screens use the sidebar instead. */
export function TopBar() {
  useThemePref(); // re-render when the theme changes anywhere
  const current = document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
  const next = current === "dark" ? "light" : "dark";
  return (
    <div className="topbar">
      <div className="tb-brand">
        <span className="tb-mark" aria-hidden="true">J</span>
        <span className="tb-name">JobiFy</span>
        <span className="tb-ver">{__APP_VERSION__.split(".").slice(0, 2).join(".")}</span>
      </div>
      <button
        type="button"
        className="tb-btn"
        aria-label={`Switch to ${next} theme`}
        onClick={() => setTheme(next)}
      >
        {current === "dark" ? <Sun size={14} aria-hidden="true" /> : <Moon size={14} aria-hidden="true" />}
      </button>
    </div>
  );
}
