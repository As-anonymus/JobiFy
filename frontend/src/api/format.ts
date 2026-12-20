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

const LABELS: Record<string, string> = { full_time: "Full-time" };

/** A stored enum value for display ("naukri" → "Naukri", "full_time" → "Full-time"); free text passes through. */
export function chipLabel(value: string): string {
  if (LABELS[value]) return LABELS[value];
  if (!/^[a-z_]+$/.test(value)) return value;
  const s = value.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** "jane.doe42@x.com" → "Jane": the email's first word of letters, title-cased; null if none. */
export function firstName(email: string | undefined): string | null {
  const word = (email ?? "").split("@")[0].replace(/\d/g, "").split(/[^\p{L}]+/u).find(Boolean);
  return word ? word.charAt(0).toUpperCase() + word.slice(1).toLowerCase() : null;
}

/** The portals fed by Apify (no login, no apply queue). */
export const SOURCE_PORTALS = ["linkedin", "careers", "linkedin_posts", "indeed"];
export const isSource = (portal: string): boolean => SOURCE_PORTALS.includes(portal);
/** The portals the apply queue works: the browser portals, plus LinkedIn (a source that is also applied by Easy Apply). */
export const isApplyPortal = (portal: string): boolean => !isSource(portal) || portal === "linkedin";
/** What a LinkedIn challenge asks of the owner (the backend stores the same text as the portal's last_error). */
export const LINKEDIN_LOGIN_MESSAGE = "LinkedIn needs you to sign in or verify: tap Sign in";
export const SOURCE_LABELS: Record<string, string> = {
  linkedin: "LinkedIn",
  careers: "Company careers",
  linkedin_posts: "LinkedIn post",
  indeed: "Indeed",
};

/** "Open on LinkedIn" / "Open on Indeed" for a link on that site (or a subdomain), else "Company site". */
export function siteLabel(url: string | null | undefined): string {
  try {
    const host = new URL(url ?? "").hostname.toLowerCase();
    if (host === "linkedin.com" || host.endsWith(".linkedin.com")) return "Open on LinkedIn";
    if (host === "indeed.com" || host.endsWith(".indeed.com")) return "Open on Indeed";
  } catch {
    /* not a URL */
  }
  return "Company site";
}

/** The shared Naukri inbox page an invite posting stores as its url: not a job page. */
export const INBOX_URL = "https://www.naukri.com/mnjuser/inbox";

/** A UTC ISO time as local "Fri, 12 Dec, 14:30". */
export const formatLocal = (iso: string): string =>
  new Date(iso).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

const pad = (n: number) => String(n).padStart(2, "0");
/** A UTC ISO time as the local "YYYY-MM-DDTHH:mm" a datetime-local input takes. */
export function toLocalInput(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
/** A datetime-local value (local time) as a UTC ISO string; null when empty. */
export const fromLocalInput = (v: string): string | null => (v ? new Date(v).toISOString() : null);

/** The button text for a link in a recruiter's message. */
export function linkLabel(l: { text: string; url: string }): string {
  if (/\/questionnaire\//i.test(l.url)) return "Open questionnaire";
  const t = l.text.replace(/^click here to\s+/i, "").trim();
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : "Open link";
}
