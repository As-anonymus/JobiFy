import { useQuery } from "@tanstack/react-query";
import { NavLink } from "react-router-dom";
import { apiGet } from "../api/client";
import type { Home } from "../api/types";

const TABS = [
  { to: "/", label: "Home", icon: "⌂" },
  { to: "/review", label: "Review", icon: "▤" },
  { to: "/tracker", label: "Tracker", icon: "◷" },
  { to: "/profiles", label: "Profiles", icon: "◎" },
  { to: "/more", label: "More", icon: "⋯" },
];

export function TabBar() {
  const { data } = useQuery({ queryKey: ["home"], queryFn: () => apiGet<Home>("/api/home") });
  const pending = data?.today.needs_review ?? 0;
  return (
    <nav className="tabs">
      {TABS.map((t) => (
        <NavLink key={t.to} to={t.to} end={t.to === "/"} className={({ isActive }) => `tab${isActive ? " on" : ""}`}>
          <span className="ic">{t.icon}</span>
          <span>{t.label}</span>
          {t.to === "/review" && pending > 0 && <span className="badge">{pending}</span>}
        </NavLink>
      ))}
    </nav>
  );
}
