import type { PortalHealth } from "./types";

/**
 * "next scan in N min" (rounded up) from the earliest next_scan_at, "scan overdue" once that
 * time has passed (a scan is running or the worker is stuck), or "next scan pending".
 */
export function nextScanLabel(portals: Pick<PortalHealth, "next_scan_at">[]): string {
  const times = portals.flatMap((p) => (p.next_scan_at ? [new Date(p.next_scan_at).getTime()] : []));
  if (times.length === 0) return "next scan pending";
  const ms = Math.min(...times) - Date.now();
  if (ms <= 0) return "scan overdue";
  return `next scan in ${Math.ceil(ms / 60000)} min`;
}

/** "Last scan 20m ago", or "No scan yet". */
export function lastScanLabel(iso: string | null, now: number = Date.now()): string {
  return iso ? `Last scan ${relativeTime(iso, now)} ago` : "No scan yet";
}

/** Compact relative time: "Xm", "Xh" or "Xd" since `iso` (never negative). */
export function relativeTime(iso: string, now: number = Date.now()): string {
  const mins = Math.max(0, Math.floor((now - new Date(iso).getTime()) / 60000));
  if (mins < 60) return `${mins}m`;
  if (mins < 60 * 24) return `${Math.floor(mins / 60)}h`;
  return `${Math.floor(mins / (60 * 24))}d`;
}
