import { useMutation, useQueryClient } from "@tanstack/react-query";
import { apiSend } from "../api/client";
import type { ApplicationCard } from "../api/types";
import { useToast } from "./ToastHost";

/** Save a company-site job to apply to later by hand (Review › Saved), or take it off the list. */
export function useSaveJob() {
  const qc = useQueryClient();
  const { show } = useToast();
  const m = useMutation({
    mutationFn: ({ id, saved }: { id: number; saved: boolean }) =>
      apiSend<ApplicationCard>("PUT", `/api/applications/${id}/saved`, { saved }),
    onSuccess: (_card, { id, saved }) => {
      void qc.invalidateQueries({ queryKey: ["review"] });
      void qc.invalidateQueries({ queryKey: ["application", String(id)] });
      show(saved
        ? { text: "Saved for later: Review › Saved" }
        : { text: "Removed from Saved", undo: async () => { await m.mutateAsync({ id, saved: true }); } });
    },
    onError: (e) => show({ text: e instanceof Error ? e.message : "Request failed" }),
  });
  return m;
}

function BookmarkIcon({ on }: { on: boolean }) {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" fill={on ? "currentColor" : "none"}
      stroke="currentColor" strokeWidth="2" strokeLinejoin="round">
      <path d="M6 3h12v18l-6-4.5L6 21z" />
    </svg>
  );
}

/** The card's icon (Review) or the page's text button (job details). */
export function SaveButton({ card, variant = "icon", className }: { card: ApplicationCard; variant?: "icon" | "text"; className?: string }) {
  const save = useSaveJob();
  const on = !!card.saved_at;
  const label = on ? "Saved" : "Save for later";
  const toggle = () => save.mutate({ id: card.id, saved: !on });
  if (variant === "icon") {
    return (
      <button type="button" className={`icon-btn save-btn${on ? " on" : ""}`} aria-label={on ? "Remove from Saved" : "Save for later"}
        aria-pressed={on} disabled={save.isPending} onClick={toggle}>
        <BookmarkIcon on={on} />
      </button>
    );
  }
  return (
    <button type="button" className={`${className ?? "btn sec"} save-btn${on ? " on" : ""}`} aria-pressed={on}
      disabled={save.isPending} onClick={toggle}>
      <BookmarkIcon on={on} /> {label}
    </button>
  );
}
