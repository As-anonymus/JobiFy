import { isSource } from "./format";
import type { ApplicationCard } from "./types";

const onLinkedIn = (url: string | null | undefined): boolean => {
  try {
    const host = new URL(url ?? "").hostname.toLowerCase();
    return host === "linkedin.com" || host.endsWith(".linkedin.com");
  } catch {
    return false;
  }
};

/** How a job is applied to: an invite answered off-app (form or mail), Workday (the app applies),
 * another company site (the owner applies there, then marks it), or here on the portal.
 * The backend enforces the same rules (`_block_invite` and the apply endpoint's company-site check). */
export type ApplyKind = "invite" | "workday" | "external" | "native";
export function applyKind(c: ApplicationCard): ApplyKind {
  if (c.invite && c.invite.kind !== "direct") return "invite";
  // Workday and Greenhouse: the app's own robot applies on the company's careers site.
  if (c.job.external_kind === "workday" || c.job.external_kind === "greenhouse") return "workday";
  // A LinkedIn job still on linkedin.com is an Easy Apply candidate: the app applies there.
  if (c.job.portal === "linkedin" && onLinkedIn(c.job.external_url)) return "native";
  if (c.job.external_kind) return "external";
  // An Apify source job always links elsewhere; one without a link is still never applied by the app.
  if (isSource(c.job.portal)) return "external";
  return "native";
}

/** The app applies to the job itself (so it gets an Apply button). */
export const appliesHere = (c: ApplicationCard): boolean => {
  const kind = applyKind(c);
  return kind === "workday" || kind === "native";
};

export const isEmail = (v: string | null | undefined): v is string =>
  !!v && /^[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$/.test(v);

/** The failure reasons the backend writes when a CAPTCHA or an email-verification challenge stopped the
 * apply (backend/jobapp/portals/workday/adapter.py: `_captcha` and `_verify`). A retry would meet the same
 * challenge, so these open the posting for the owner instead. Naukri's CAPTCHA/OTP never fails a job: it
 * stops the portal as needs_login and requeues the job. "Connect Gmail …" is not here: connecting Gmail
 * and retrying works. */
const CHALLENGE_REASONS = [
  /^CAPTCHA on /,
  /^Workday still asks to verify the email for /,
  /^Verify your email for /,
  /^Verification link didn't work for /,
];

/** A failed apply that a CAPTCHA or verification challenge stopped. */
export const isChallengeFailure = (c: ApplicationCard): boolean =>
  c.status === "failed" && CHALLENGE_REASONS.some((re) => re.test(c.last_error));
