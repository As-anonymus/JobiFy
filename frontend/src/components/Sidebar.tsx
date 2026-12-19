import { PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { useUpdateStatus } from "./AppUpdates";
import { useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { NAV, navIndex, useNavHome } from "./nav";

export const SIDEBAR_KEY = "sidebar-collapsed";

/** Wide-screen navigation (900px and wider): the same 5 items, badges, a collapse toggle (remembered) and the owner block. */
export function Sidebar() {
  const home = useNavHome();
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(SIDEBAR_KEY) === "1";
    } catch {
      return false;
    }
  });
  const toggle = () => {
    setCollapsed(!collapsed);
    try {
      localStorage.setItem(SIDEBAR_KEY, collapsed ? "0" : "1");
    } catch {
      /* not remembered in private mode */
    }
  };
  const idx = navIndex(useLocation().pathname);
  const update = useUpdateStatus();
  const pending = home?.today.needs_review ?? 0;
  const name = home?.owner_name?.trim() ?? "";
  const status = !home ? null : home.worker.paused ? "Paused" : home.worker.portals.some((p) => p.scanning) ? "Scanning" : "Running";
  const tone = status === "Paused" ? "warn" : "ok";
  return (
    <aside className={`sidebar${collapsed ? " collapsed" : ""}`} aria-label="Sidebar">
      <div className="brand">
        <span className="mark" aria-hidden="true"><i /><i /><i /></span>
        <span className="name">JobiFy</span>
      </div>
      <nav aria-label="Main" style={{ "--i": Math.max(idx, 0) } as React.CSSProperties}>
        <span className={`tab-ind${idx < 0 ? " off" : ""}`} aria-hidden="true" />
        {NAV.map(({ to, label, icon: Icon }) => (
          <NavLink key={to} to={to} end={to === "/"} aria-label={collapsed ? label : undefined} title={collapsed ? label : undefined} className={({ isActive }) => `tab${isActive ? " on" : ""}`}>
            <Icon size={20} aria-hidden="true" />
            <span className="lbl">{label}</span>
            {to === "/review" && pending > 0 && <span className="badge" aria-label={`${pending} to review`}>{pending}</span>}
            {to === "/profile" && update?.available && <span className="badge dot" aria-label="Update available" />}
          </NavLink>
        ))}
      </nav>
      <div className="foot">
        <div className="owner">
          <span className="av" aria-hidden="true">
            {(name[0] ?? "J").toUpperCase()}
            {status && <span className={`dot ${tone}${status === "Running" ? " pulse" : ""}`} />}
          </span>
          <div className="who">
            {name && <div className="nm"><span className="clip1" title={name}>{name}</span></div>}
            {status && (
              <div className="stt" role="status">
                <span className={`dot ${tone}${status === "Running" ? " pulse" : ""}`} aria-hidden="true" />
                {status}
              </div>
            )}
          </div>
        </div>
        <button type="button" className="toggle" onClick={toggle} aria-expanded={!collapsed} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
          {collapsed ? <PanelLeftOpen size={20} aria-hidden="true" /> : <PanelLeftClose size={20} aria-hidden="true" />}
        </button>
      </div>
    </aside>
  );
}
