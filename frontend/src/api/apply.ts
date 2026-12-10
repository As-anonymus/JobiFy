import type { ApplicationCard } from "./types";

/** How a job is applied to: an invite answered off-app (form or mail), Workday (the app applies),
 * another company site (the owner applies there, then marks it), or here on the portal.
 * The backend enforces the same rules (`_block_invite` and the apply endpoint's company-site check). */
export type ApplyKind = "invite" | "workday" | "external" | "native";
export function applyKind(c: ApplicationCard): ApplyKind {
  if (c.invite && c.invite.kind !== "direct") return "invite";
  if (c.job.external_kind === "workday") return "workday";
  if (c.job.external_kind) return "external";
  return "native";
}

/** The app applies to the job itself (so it gets an Apply button). */
export const appliesHere = (c: ApplicationCard): boolean => {
  const kind = applyKind(c);
  return kind === "workday" || kind === "native";
};

export const isEmail = (v: string | null | undefined): v is string =>
  !!v && /^[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$/.test(v);
