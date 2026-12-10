import { NavLink } from "react-router-dom";
import { NAV, useNavHome } from "./nav";

/** Bottom tab bar on phones: Home, Review, Tracker, Analytics, Profile. */
export function TabBar() {
  const pending = useNavHome()?.today.needs_review ?? 0;
  return (
    <nav className="tabs" aria-label="Main">
      {NAV.map(({ to, label, icon: Icon }) => (
        <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => `tab${isActive ? " on" : ""}`}>
          <Icon aria-hidden="true" />
          <span className="lbl">{label}</span>
          {to === "/review" && pending > 0 && <span className="badge" aria-label={`${pending} to review`}>{pending}</span>}
        </NavLink>
      ))}
    </nav>
  );
}
