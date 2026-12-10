import { useQuery } from "@tanstack/react-query";
import { NavLink } from "react-router-dom";
import { apiGet } from "../api/client";
import type { Home } from "../api/types";

const TABS = [
  { to: "/", label: "Home", icon: "⌂" },
  { to: "/review", label: "Review", icon: "▤" },
  { to: "/tracker", label: "Tracker", icon: "◷" },
  { to: "/profile", label: "Profile", icon: "◎" },
];

/** Bottom tab bar on phones; theme.css turns it into a left rail at 900px and wider. */
export function TabBar() {
  const { data } = useQuery({ queryKey: ["home"], queryFn: () => apiGet<Home>("/api/home") });
  const pending = data?.today.needs_review ?? 0;
  return (
    <nav className="tabs" aria-label="Main">
      {TABS.map((t) => (
        <NavLink key={t.to} to={t.to} end={t.to === "/"} className={({ isActive }) => `tab${isActive ? " on" : ""}`}>
          <span className="ic" aria-hidden="true">{t.icon}</span>
          <span className="lbl">{t.label}</span>
          {t.to === "/review" && pending > 0 && <span className="badge">{pending}</span>}
        </NavLink>
      ))}
    </nav>
  );
}
