import type { PortalHealth } from "./types";

/** "next scan in N min" (rounded up, minimum 1) from the earliest next_scan_at, or "next scan pending". */
export function nextScanLabel(portals: Pick<PortalHealth, "next_scan_at">[]): string {
  const times = portals.flatMap((p) => (p.next_scan_at ? [new Date(p.next_scan_at).getTime()] : []));
  if (times.length === 0) return "next scan pending";
  const mins = Math.max(1, Math.ceil((Math.min(...times) - Date.now()) / 60000));
  return `next scan in ${mins} min`;
}

/** Compact relative time: "Xm", "Xh" or "Xd" since `iso` (never negative). */
export function relativeTime(iso: string, now: number = Date.now()): string {
  const mins = Math.max(0, Math.floor((now - new Date(iso).getTime()) / 60000));
  if (mins < 60) return `${mins}m`;
  if (mins < 60 * 24) return `${Math.floor(mins / 60)}h`;
  return `${Math.floor(mins / (60 * 24))}d`;
}
