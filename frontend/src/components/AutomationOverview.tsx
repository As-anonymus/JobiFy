import type React from "react";
import { relativeTime } from "../api/format";
import type { PortalHealth } from "../api/types";

/** "in 12 min", "overdue" or "pending" from the earliest next scan. */
export function nextScanShort(portals: Pick<PortalHealth, "next_scan_at">[]): string {
  const times = portals.flatMap((p) => (p.next_scan_at ? [new Date(p.next_scan_at).getTime()] : []));
  if (times.length === 0) return "pending";
  const ms = Math.min(...times) - Date.now();
  return ms <= 0 ? "overdue" : `in ${Math.ceil(ms / 60000)} min`;
}

/** The strip above the source cards: status, today's scan and apply counts, the next scan and the last good one. */
export function AutomationOverview({ status, scanned, matched, applied, cap, mailsSent, nextScan, lastSynced }: {
  status: "Running" | "Scanning" | "Paused";
  scanned: number | null | undefined;
  matched: number | null | undefined;
  applied: number;
  cap: number;
  mailsSent?: number;
  nextScan: string;
  lastSynced: string | null | undefined;
}) {
  const stats: [string, string][] = [
    ["Status", status],
    ["Scanned today", scanned == null ? "—" : String(scanned)],
    ["Matched today", matched == null ? "—" : String(matched)],
    ["Applied today", `${applied} / ${cap}`],
    ["Mails sent today", mailsSent == null ? "—" : String(mailsSent)],
    ["Next scan", nextScan],
    ["Last successful scan", lastSynced ? `${relativeTime(lastSynced)} ago` : "—"],
  ];
  // A slow, endless left-moving loop: the second copy draws its text from data attributes (CSS),
  // so each figure is in the page text and the accessible tree once.
  return (
    <div className="card ov" style={{ "--n": stats.length } as React.CSSProperties}>
      <div className="ov-track">
        {stats.map(([k, v]) => (
          <div className="stat" key={k}>
            <b>{v}</b>
            <span>{k}</span>
          </div>
        ))}
        {stats.map(([k, v]) => (
          <div className="stat ov-copy" key={`copy-${k}`} aria-hidden="true">
            <b data-t={v} />
            <span data-t={k} />
          </div>
        ))}
      </div>
    </div>
  );
}
