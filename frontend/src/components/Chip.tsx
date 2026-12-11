import { Marquee } from "./Marquee";
import type { ChipKind } from "../api/types";

const CHIPS: Record<ChipKind, { label: string; cls: string }> = {
  queued: { label: "Queued", cls: "c-acc" },
  applying: { label: "Applying…", cls: "c-acc" },
  applied: { label: "Applied", cls: "c-ok" },
  mail_sent: { label: "Mail sent", cls: "c-acc" },
  followed_up: { label: "Followed up", cls: "c-acc" },
  viewed: { label: "Viewed", cls: "" },
  replied: { label: "Replied ✉", cls: "c-vio" },
  replied_probable: { label: "Replied?", cls: "c-vio" },
  interview: { label: "Interview", cls: "c-ok" },
  rejected: { label: "Rejected", cls: "c-bad" },
  offer: { label: "Offer", cls: "c-ok" },
  failed: { label: "Failed", cls: "c-bad" },
  takeover: { label: "Taking over", cls: "c-acc" },
  takeover_queued: { label: "Take over queued", cls: "c-acc" },
};

export function Chip({ kind }: { kind: ChipKind }) {
  const c = CHIPS[kind];
  if (!c) return null;
  return <span className={`chip ${c.cls}`.trim()}><Marquee>{c.label}</Marquee></span>;
}
