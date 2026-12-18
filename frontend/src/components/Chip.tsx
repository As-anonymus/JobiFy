import type { ChipKind } from "../api/types";

// Colour names a status: sent = go (c-ok), needs you = signal (c-sig), failed = stop (c-bad),
// replies and interviews = wire (c-acc), closed or waiting = dust (no class).
const CHIPS: Record<ChipKind, { label: string; cls: string }> = {
  queued: { label: "Queued", cls: "" },
  applying: { label: "Applying…", cls: "c-acc" },
  applied: { label: "Applied", cls: "c-ok" },
  mail_sent: { label: "Mail sent", cls: "c-ok" },
  followed_up: { label: "Followed up", cls: "c-ok" },
  viewed: { label: "Viewed", cls: "" },
  replied: { label: "Replied ✉", cls: "c-acc" },
  replied_probable: { label: "Replied?", cls: "c-acc" },
  interview: { label: "Interview", cls: "c-acc" },
  rejected: { label: "Rejected", cls: "" },
  offer: { label: "Offer", cls: "c-ok" },
  failed: { label: "Failed", cls: "c-bad" },
  takeover: { label: "Taking over", cls: "c-sig" },
  takeover_queued: { label: "Take over queued", cls: "c-sig" },
};

export function Chip({ kind }: { kind: ChipKind }) {
  const c = CHIPS[kind];
  if (!c) return null;
  return <span className={`chip ${c.cls}`.trim()}>{c.label}</span>;
}
