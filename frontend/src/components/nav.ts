import { useQuery } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";
import { ChartColumn, FileCheck, House, Inbox, ListChecks, User, type LucideIcon } from "lucide-react";
import { apiGet } from "../api/client";
import type { Home } from "../api/types";

export const NAV: { to: string; label: string; icon: LucideIcon }[] = [
  { to: "/", label: "Home", icon: House },
  { to: "/review", label: "Review", icon: Inbox },
  { to: "/tracker", label: "Tracker", icon: ListChecks },
  { to: "/analytics", label: "Analytics", icon: ChartColumn },
  { to: "/resume", label: "Resume", icon: FileCheck },
  { to: "/profile", label: "Profile", icon: User },
];

/** The index of the NAV item `path` belongs to (as NavLink decides it), or -1. */
export function navIndex(path: string): number {
  return NAV.findIndex(({ to }) => (to === "/" ? path === "/" : path === to || path.startsWith(`${to}/`)));
}

/** The /api/home data the navigation needs (shared with Home through the same query key). */
export function useNavHome() {
  return useQuery({ queryKey: ["home"], queryFn: () => apiGet<Home>("/api/home") }).data;
}

/** True while `query` matches; false where matchMedia is missing (tests, old browsers). */
export function useMedia(query: string): boolean {
  return useSyncExternalStore(
    (cb) => {
      if (typeof matchMedia !== "function") return () => {};
      const m = matchMedia(query);
      m.addEventListener("change", cb);
      return () => m.removeEventListener("change", cb);
    },
    () => typeof matchMedia === "function" && matchMedia(query).matches,
  );
}
