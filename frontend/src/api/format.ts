import type { PortalHealth } from "./types";

/** "next scan in N min" (rounded up, minimum 1) from the earliest next_scan_at, or "next scan pending". */
export function nextScanLabel(portals: Pick<PortalHealth, "next_scan_at">[]): string {
  const times = portals.flatMap((p) => (p.next_scan_at ? [new Date(p.next_scan_at).getTime()] : []));
  if (times.length === 0) return "next scan pending";
  const mins = Math.max(1, Math.ceil((Math.min(...times) - Date.now()) / 60000));
  return `next scan in ${mins} min`;
}
