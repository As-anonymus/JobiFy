import { chipLabel } from "../api/format";
import type { ApplicationEvent } from "../api/types";

const EVENT_TEXT: Record<string, string> = {
  applied: "Applied",
  mail_sent: "Mail sent",
  followed_up: "Followed up",
  mail_failed: "Email not sent",
  viewed: "Recruiter viewed",
  not_shortlisted: "Not shortlisted",
  replied: "Recruiter replied",
  replied_probable: "Possible reply",
  failed: "Apply failed",
  queued: "Queued",
  requeued: "Queued again",
  retry_later: "Will retry shortly",
  answered: "Answers sent",
  needs_answer: "Needs answers",
  invited: "Recruiter invite",
  unskipped: "Restored",
  routed: "Back to Review",
};

/** "Recruiter viewed", "Marked Interview": what the latest event says happened. */
export function eventText(e: ApplicationEvent): string {
  if (e.kind === "status_set") return e.detail === "applied" ? "Moved back to Applied" : `Marked ${chipLabel(e.detail)}`;
  return EVENT_TEXT[e.kind] ?? chipLabel(e.kind);
}

/** "4 Dec", or "4 Dec 2025" outside this year. */
export function shortDate(iso: string): string {
  const d = new Date(iso);
  const opts: Intl.DateTimeFormatOptions = { day: "numeric", month: "short" };
  if (d.getFullYear() !== new Date().getFullYear()) opts.year = "numeric";
  return d.toLocaleDateString("en-GB", opts);
}

