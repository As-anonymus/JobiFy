/** The statuses an application can move to from its own, in menu order, as the owner sets them (the
 * Tracker's status sheet and Job details' Set status). Undo moves back through the same endpoint. */
export const NEXT: Record<string, { status: string; label: string }[]> = {
  applied: [
    { status: "interview", label: "Interview" },
    { status: "rejected", label: "Rejected" },
    { status: "offer", label: "Offer" },
  ],
  interview: [
    { status: "offer", label: "Offer" },
    { status: "rejected", label: "Rejected" },
  ],
  offer: [{ status: "applied", label: "Back to applied" }],
  rejected: [{ status: "applied", label: "Back to applied" }],
};

/** The toast after a move to each status. */
export const MOVED: Record<string, string> = {
  applied: "Moved back to Applied",
  interview: "Moved to Interviewing",
  offer: "Moved to Offer",
  rejected: "Moved to Rejected",
};
