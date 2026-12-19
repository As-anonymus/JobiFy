import { NavLink, useLocation } from "react-router-dom";
import { useUpdateStatus } from "./AppUpdates";
import { NAV, navIndex, useNavHome } from "./nav";

/** Bottom tab bar on phones: Home, Review, Tracker, Analytics, Profile. One indicator slides to the active tab. */
export function TabBar() {
  const update = useUpdateStatus();
  const pending = useNavHome()?.today.needs_review ?? 0;
  const idx = navIndex(useLocation().pathname);
  return (
    <nav className="tabs" aria-label="Main" style={{ "--n": NAV.length, "--i": Math.max(idx, 0) } as React.CSSProperties}>
      <span className={`tab-ind${idx < 0 ? " off" : ""}`} aria-hidden="true" />
      {NAV.map(({ to, label, icon: Icon }) => (
        <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => `tab${isActive ? " on" : ""}`}>
          <Icon aria-hidden="true" />
          <span className="lbl">{label}</span>
          {to === "/review" && pending > 0 && <span className="badge" aria-label={`${pending} to review`}>{pending}</span>}
          {to === "/profile" && update?.available && <span className="badge dot" aria-label="Update available" />}
        </NavLink>
      ))}
    </nav>
  );
}
